"""Integration tests for DataAgentService."""

import json
import queue

import pytest
from unittest.mock import Mock, patch, MagicMock

from src.models.errors import ErrorCode
from src.services.data_agent_service import (
    DataAgentResult,
    DataAgentService,
    DataAgentServiceError,
    create_data_agent_tool,
)


@pytest.mark.integration
class TestDataAgentResult:
    """Tests for the DataAgentResult dataclass."""

    def test_create_with_text_only(self):
        result = DataAgentResult(text="分析結果テキスト")
        assert result.text == "分析結果テキスト"
        assert result.csv_urls == []

    def test_create_with_csv_urls(self):
        result = DataAgentResult(
            text="分析結果", csv_urls=["https://bucket.s3.amazonaws.com/export.csv"]
        )
        assert result.text == "分析結果"
        assert len(result.csv_urls) == 1


@pytest.mark.integration
class TestDataAgentServiceQuery:
    """Tests for DataAgentService.query()."""

    def _make_stream_lines(self, events: list[dict]) -> list[bytes]:
        lines = []
        for evt in events:
            lines.append(f"data: {json.dumps(evt, ensure_ascii=False)}".encode())
        return lines

    @patch("src.services.data_agent_service.boto3")
    def test_query_returns_data_agent_result(self, mock_boto3):
        mock_client = Mock()
        mock_boto3.client.return_value = mock_client

        events = [
            {"type": "token", "content": "結果"},
            {"type": "token", "content": "テキスト"},
            {"type": "done"},
        ]
        mock_response = MagicMock()
        mock_response.__getitem__ = lambda self, key: (
            MagicMock(iter_lines=lambda: iter(self._make_lines(events)))
            if key == "response"
            else None
        )

        resp_mock = MagicMock()
        resp_mock.iter_lines.return_value = iter(self._make_stream_lines(events))
        mock_client.invoke_agent_runtime.return_value = {"response": resp_mock}

        service = DataAgentService(runtime_arn="arn:aws:test", region="us-east-1")
        result = service.query("テスト質問")

        assert isinstance(result, DataAgentResult)
        assert result.text == "結果テキスト"
        assert result.csv_urls == []

    @patch("src.services.data_agent_service.boto3")
    def test_query_captures_csv_urls(self, mock_boto3):
        mock_client = Mock()
        mock_boto3.client.return_value = mock_client

        csv_url = "https://bucket.s3.amazonaws.com/exports/data.csv?X-Amz-Signature=abc"
        events = [
            {"type": "token", "content": "分析完了。"},
            {"type": "csv_url", "url": csv_url},
            {"type": "done"},
        ]
        resp_mock = MagicMock()
        resp_mock.iter_lines.return_value = iter(self._make_stream_lines(events))
        mock_client.invoke_agent_runtime.return_value = {"response": resp_mock}

        service = DataAgentService(runtime_arn="arn:aws:test", region="us-east-1")
        result = service.query("CSVエクスポートして")

        assert result.text == "分析完了。"
        assert result.csv_urls == [csv_url]

    @patch("src.services.data_agent_service.boto3")
    def test_query_multiple_csv_urls(self, mock_boto3):
        mock_client = Mock()
        mock_boto3.client.return_value = mock_client

        events = [
            {"type": "token", "content": "結果"},
            {"type": "csv_url", "url": "https://bucket.s3.amazonaws.com/a.csv"},
            {"type": "csv_url", "url": "https://bucket.s3.amazonaws.com/b.csv"},
            {"type": "done"},
        ]
        resp_mock = MagicMock()
        resp_mock.iter_lines.return_value = iter(self._make_stream_lines(events))
        mock_client.invoke_agent_runtime.return_value = {"response": resp_mock}

        service = DataAgentService(runtime_arn="arn:aws:test", region="us-east-1")
        result = service.query("2つのCSVをエクスポート")

        assert len(result.csv_urls) == 2

    @patch("src.services.data_agent_service.boto3")
    def test_query_ignores_empty_csv_url(self, mock_boto3):
        mock_client = Mock()
        mock_boto3.client.return_value = mock_client

        events = [
            {"type": "token", "content": "結果"},
            {"type": "csv_url", "url": ""},
            {"type": "done"},
        ]
        resp_mock = MagicMock()
        resp_mock.iter_lines.return_value = iter(self._make_stream_lines(events))
        mock_client.invoke_agent_runtime.return_value = {"response": resp_mock}

        service = DataAgentService(runtime_arn="arn:aws:test", region="us-east-1")
        result = service.query("テスト")

        assert result.csv_urls == []

    @patch("src.services.data_agent_service.boto3")
    def test_query_raises_on_error_event(self, mock_boto3):
        mock_client = Mock()
        mock_boto3.client.return_value = mock_client

        events = [
            {"type": "error", "content": "SQL実行エラー"},
        ]
        resp_mock = MagicMock()
        resp_mock.iter_lines.return_value = iter(self._make_stream_lines(events))
        mock_client.invoke_agent_runtime.return_value = {"response": resp_mock}

        service = DataAgentService(runtime_arn="arn:aws:test", region="us-east-1")
        with pytest.raises(DataAgentServiceError) as exc_info:
            service.query("エラーになる質問")
        assert exc_info.value.code is ErrorCode.DATA_AGENT_CONNECTION_FAILED


@pytest.mark.integration
class TestCreateDataAgentTool:
    """Tests for create_data_agent_tool."""

    @patch("src.services.data_agent_service.boto3")
    def test_csv_url_sent_to_event_queue(self, mock_boto3):
        mock_client = Mock()
        mock_boto3.client.return_value = mock_client

        csv_url = "https://bucket.s3.amazonaws.com/export.csv"
        events = [
            {"type": "token", "content": "完了"},
            {"type": "csv_url", "url": csv_url},
            {"type": "done"},
        ]
        lines = [f"data: {json.dumps(e, ensure_ascii=False)}".encode() for e in events]
        resp_mock = MagicMock()
        resp_mock.iter_lines.return_value = iter(lines)
        mock_client.invoke_agent_runtime.return_value = {"response": resp_mock}

        eq: queue.Queue = queue.Queue()
        tool_fn = create_data_agent_tool("arn:aws:test", "us-east-1", event_queue=eq)

        result = tool_fn(question="CSVエクスポート")

        assert "完了" in result
        assert csv_url in result

        events_received = []
        while not eq.empty():
            events_received.append(eq.get_nowait())

        types = [e["type"] for e in events_received]
        assert "tool_call" in types
        assert "tool_result" in types
        assert "csv_url" in types

        csv_evt = next(e for e in events_received if e["type"] == "csv_url")
        assert csv_evt["url"] == csv_url


@pytest.mark.integration
class TestDownloadCsvUrlCheck:
    """The CSV URL comes from the agent, so only S3 over HTTPS is fetched and
    redirects are never followed (a redirect could reach the task-role
    credential endpoint)."""

    @pytest.mark.parametrize(
        "url",
        [
            "http://bucket.s3.ap-northeast-1.amazonaws.com/a.csv",
            "https://ec2-1-2-3-4.compute-1.amazonaws.com/a.csv",
            "https://bedrock-runtime.us-east-1.amazonaws.com/a.csv",
            "https://evil-s3.amazonaws.com/a.csv",
            "https://s3-123.us-east-1.elb.amazonaws.com/a.csv",
            "https://x.s3.compute-1.amazonaws.com/a.csv",
            "https://bucket.s3.amazonaws.com.attacker.example/a.csv",
            "https://169.254.170.2/v2/credentials/x",
            "file:///etc/passwd",
        ],
    )
    def test_non_s3_https_url_is_rejected_without_fetching(self, url):
        with patch("src.services.data_agent_service._CSV_OPENER") as opener:
            with pytest.raises(DataAgentServiceError) as exc_info:
                DataAgentService.download_csv(url)
        assert exc_info.value.code == ErrorCode.DATA_AGENT_DOWNLOAD_URL_REJECTED
        opener.open.assert_not_called()

    @pytest.mark.parametrize(
        "url",
        [
            "https://bucket.s3.ap-northeast-1.amazonaws.com/a.csv?X-Amz-Signature=x",
            "https://bucket.s3.amazonaws.com/a.csv",
            "https://s3.ap-northeast-1.amazonaws.com/bucket/a.csv",
            "https://s3.amazonaws.com/bucket/a.csv",
            "https://bucket.s3-ap-northeast-1.amazonaws.com/a.csv",
            "https://bucket.s3.us-gov-west-1.amazonaws.com/a.csv",
        ],
    )
    def test_s3_https_url_is_fetched_with_the_no_redirect_opener(self, url):
        response = MagicMock()
        response.read.return_value = b"a,b\n1,2\n"
        response.__enter__.return_value = response
        with patch("src.services.data_agent_service._CSV_OPENER") as opener:
            opener.open.return_value = response
            assert DataAgentService.download_csv(url) == b"a,b\n1,2\n"
        opener.open.assert_called_once()

    def test_redirect_is_rejected(self):
        from urllib.request import Request

        from src.services.data_agent_service import _RejectRedirect

        handler = _RejectRedirect()
        request = Request("https://bucket.s3.amazonaws.com/a.csv")
        with pytest.raises(DataAgentServiceError) as exc_info:
            handler.redirect_request(
                request, None, 302, "Found", {}, "http://169.254.170.2/v2/credentials"
            )
        assert exc_info.value.code == ErrorCode.DATA_AGENT_DOWNLOAD_URL_REJECTED
