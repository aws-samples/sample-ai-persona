"""
Data analysis agent integration service

Queries the data analysis agent on AgentCore Runtime and
exposes it to the persona generation agent as a Strands @tool.
"""

import json
import logging
import queue
import re
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import boto3
from botocore.config import Config as BotoConfig

from ..models.errors import CodedError, ErrorCode

logger = logging.getLogger(__name__)


@dataclass
class DataAgentResult:
    """Response result from the DataAgent."""

    text: str
    csv_urls: list[str] = field(default_factory=list)


class DataAgentServiceError(CodedError):
    """Errors raised by the DataAgent service."""


#: S3 hosts a DataAgent signed URL may point at: virtual-hosted
#: (``<bucket>.s3[.<region>].amazonaws.com``) or path-style
#: (``s3[.<region>].amazonaws.com``), with ``s3-<region>`` as the legacy form.
#: Only a region may follow ``s3``: the URL comes from the agent, and a name
#: such as ``s3-x.<region>.elb.amazonaws.com`` (a load balancer named ``s3``)
#: or EC2 public DNS is not S3.
_S3_HOST = re.compile(
    r"(?:[a-z0-9][a-z0-9.-]*\.)?s3(?:[.-][a-z]{2}(?:-[a-z]+)+-[0-9]+)?\.amazonaws\.com"
)


class _RejectRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect of a CSV download.

    The host check covers only the first URL; following a redirect could
    reach a host it never saw, such as the task-role credential endpoint.
    """

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        raise DataAgentServiceError(
            f"csv download redirected ({code})",
            code=ErrorCode.DATA_AGENT_DOWNLOAD_URL_REJECTED,
        )


_CSV_OPENER = urllib.request.build_opener(_RejectRedirect)


class DataAgentService:
    """Service that queries the DataAgent DWH Agent on AgentCore Runtime."""

    def __init__(self, runtime_arn: str, region: str) -> None:
        self._runtime_arn = runtime_arn
        self._client = boto3.client(
            "bedrock-agentcore",
            region_name=region,
            config=BotoConfig(read_timeout=600, connect_timeout=120),
        )

    def query(self, question: str) -> DataAgentResult:
        """Query the DataAgent in natural language and return the answer text and CSV URLs.

        Args:
            question: A question about the data

        Returns:
            DataAgentResult (text response + list of CSV URLs)

        Raises:
            DataAgentServiceError: If the query fails
        """
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        session_id = f"persona-data_agent-{ts}-{uuid.uuid4().hex[:8]}"

        payload = json.dumps(
            {
                "prompt": question,
                "user_id": "persona-system",
            }
        ).encode()

        logger.info("Starting DataAgent query: %s", question[:100])

        try:
            resp = self._client.invoke_agent_runtime(
                agentRuntimeArn=self._runtime_arn,
                runtimeSessionId=session_id,
                payload=payload,
            )

            chunks: list[str] = []
            csv_urls: list[str] = []
            for line in resp["response"].iter_lines():
                if not line:
                    continue
                s = line.decode("utf-8")
                if not s.startswith("data: "):
                    continue
                evt = json.loads(s[6:])
                if evt.get("type") == "token":
                    chunks.append(evt["content"])
                elif evt.get("type") == "csv_url":
                    url = evt.get("url", "")
                    if url:
                        csv_urls.append(url)
                elif evt.get("type") == "error":
                    raise DataAgentServiceError(
                        f"data agent returned an error event: {evt.get('content', '')}",
                        code=ErrorCode.DATA_AGENT_CONNECTION_FAILED,
                    )
                elif evt.get("type") == "done":
                    break

            result = "".join(chunks)
            if not result:
                raise DataAgentServiceError(
                    "data agent returned no result",
                    code=ErrorCode.SEGMENT_CSV_URL_MISSING,
                )

            logger.info(
                "DataAgent query completed (%d chars, %d csv_urls)",
                len(result),
                len(csv_urls),
            )
            return DataAgentResult(text=result, csv_urls=csv_urls)

        except DataAgentServiceError:
            raise
        except Exception as e:
            raise DataAgentServiceError(
                f"data agent query failed ({type(e).__name__})",
                code=ErrorCode.DATA_AGENT_CONNECTION_FAILED,
            ) from e

    @staticmethod
    def download_csv(url: str) -> bytes:
        """Download a CSV from a signed URL generated by the DataAgent.

        Accepts only HTTPS S3 URLs, refuses redirects, and fetches with an HTTP
        timeout.

        Raises:
            DataAgentServiceError: If the URL is invalid or the download fails
        """
        from urllib.parse import urlparse

        parsed = urlparse(url)
        if parsed.scheme != "https":
            raise DataAgentServiceError(
                "invalid url scheme",
                code=ErrorCode.DATA_AGENT_DOWNLOAD_URL_REJECTED,
            )
        if not parsed.hostname or not _S3_HOST.fullmatch(parsed.hostname):
            raise DataAgentServiceError(
                "url host is not an s3 endpoint",
                code=ErrorCode.DATA_AGENT_DOWNLOAD_URL_REJECTED,
            )
        try:
            with _CSV_OPENER.open(url, timeout=120) as resp:
                data = bytes(resp.read())
            # Decompress if gzip-compressed
            if data[:2] == b"\x1f\x8b":
                import gzip

                data = gzip.decompress(data)
            return data
        except DataAgentServiceError:
            raise
        except Exception as e:
            raise DataAgentServiceError(
                f"csv download failed ({type(e).__name__})",
                code=ErrorCode.DATA_AGENT_CONNECTION_FAILED,
            ) from e


def create_data_agent_tool(
    runtime_arn: str, region: str, event_queue: "queue.Queue[dict] | None" = None
) -> Any:
    """Wrap a DataAgent query as a Strands @tool and return it.

    Args:
        runtime_arn: AgentCore Runtime ARN
        region: AWS region
        event_queue: Queue for real-time events (optional)

    Returns:
        Strands tool function
    """
    from strands import tool

    service = DataAgentService(runtime_arn, region)

    @tool
    def ask_data_agent(question: str) -> str:
        """社内データウェアハウス（DWH）に自然言語で問い合わせる。
        利用可能なテーブルやデータの分析、集計、傾向把握ができる。
        まず「利用可能なテーブル一覧」を確認してからデータ構造に合った質問をすると効果的。

        Args:
            question: データに関する質問。例: "利用可能なテーブル一覧を教えて", "顧客の年代別分布を教えて"
        """
        if event_queue is not None:
            event_queue.put(
                {
                    "type": "tool_call",
                    "content": "データ分析エージェントに問い合わせ中...",
                    "detail": question,
                }
            )
        agent_result = service.query(question)
        if event_queue is not None:
            event_queue.put(
                {
                    "type": "tool_result",
                    "tool_name": "ask_data_agent",
                    "content": agent_result.text,
                }
            )
            for url in agent_result.csv_urls:
                event_queue.put({"type": "csv_url", "url": url})
        if agent_result.csv_urls:
            return (
                agent_result.text
                + "\n\nCSVダウンロードURL:\n"
                + "\n".join(agent_result.csv_urls)
            )
        return agent_result.text

    return ask_data_agent
