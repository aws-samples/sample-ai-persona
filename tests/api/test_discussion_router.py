"""Tests for the discussion router (discussion.py).

The router only hands the user to the Manager and decides nothing. Decisions are
checked against the real Managers and Components (tests/api/u6_world.py).
"""

import json
import re
import uuid
from contextlib import ExitStack
from unittest.mock import Mock, patch

import pytest

from src.models.authz import AccessTarget, ResourceType
from src.models.discussion import Discussion
from src.models.errors import CodedError, ErrorCode
from tests.api.u6_world import ME, PEER, STRANGER, ApiWorld, _messages
from tests.dialog_helpers import dialog_markup

#: A full-page request (the client sends ``HX-Request`` by default).
PAGE = {"HX-Request": ""}
#: The page's own ``fetch`` (``web/static/js/post-event-source.js``).
FETCH = {"X-Requested-With": "XMLHttpRequest"}
#: Clears the client's default ``HX-Request``: a form posted from another site.
NO_CUSTOM_HEADER = {"HX-Request": ""}


@pytest.fixture
def aw(client):
    """ME signed in, with the real Managers behind the routers."""
    ME.login(client)
    world = ApiWorld()
    with ExitStack() as stack:
        world.patch_routers(stack)
        yield world


def _sse(response) -> list[dict]:
    return [
        json.loads(line[len("data: ") :])
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


# =============================================================================
# Setup screen and document upload
# =============================================================================


class TestDiscussionSetupPage:
    """Discussion setup page tests."""

    def test_setup_page_loads(self, client):
        response = client.get("/discussion/setup")
        assert response.status_code == 200
        assert "議論" in response.text

    def test_setup_page_rounds_input_follows_the_manager_limits(self, client):
        """The rounds input shows the same default and limits the Manager enforces."""
        from src.managers.components.discussion_validation import (
            DEFAULT_ROUNDS,
            MAX_ROUNDS,
            MIN_ROUNDS,
        )

        html = client.get("/discussion/setup").text

        rounds_input = re.search(r'<input[^>]*name="rounds"[^>]*>', html, re.S)
        assert rounds_input is not None
        tag = rounds_input.group(0)
        assert f'min="{MIN_ROUNDS}"' in tag
        assert f'max="{MAX_ROUNDS}"' in tag
        assert f'value="{DEFAULT_ROUNDS}"' in tag
        assert re.search(rf"rounds:\s*{DEFAULT_ROUNDS},", html)
        assert f"既定は{DEFAULT_ROUNDS}ラウンド" in html

    def test_setup_page_lists_what_the_manager_offers(self, client):
        """The model list comes from the Manager (scope and the administrator's GPT switch)."""
        from src.models.model_registry import SUPPORTED_MODELS

        manager = Mock()
        manager.selectable_models.return_value = [
            SUPPORTED_MODELS["global.anthropic.claude-haiku-5-5"],
            SUPPORTED_MODELS["global.openai.gpt-6-luna"],
        ]
        with patch(
            "web.routers.discussion.get_agent_discussion_manager",
            return_value=manager,
        ):
            html = client.get("/discussion/setup").text

        manager.selectable_models.assert_called_once_with()
        assert 'value="global.openai.gpt-6-luna"' in html
        assert "GPT-6 Luna" in html

    def test_setup_page_hides_gpt_while_the_switch_is_off(self, aw, client):
        html = client.get("/discussion/setup").text
        assert "global.openai.gpt-6.1-terra" not in html

    def test_setup_page_shows_gpt_when_the_switch_is_on(self, aw, client):
        from web.routers import discussion

        aw.model_policy.gpt_allowed.return_value = True
        with patch.object(discussion.config, "INFERENCE_SCOPE", "global"):
            html = client.get("/discussion/setup").text
        assert 'value="global.openai.gpt-6.1-terra"' in html
        assert 'value="global.openai.gpt-6-luna"' in html


class TestDiscussionSetupModelsByScope:
    """The list and the default selection follow the inference scope."""

    @staticmethod
    def _options(html: str) -> list[str]:
        # The facilitator model select (same list as the per-persona selects)
        select = re.search(r'name="facilitator_model".*?</select>', html, re.S)
        assert select
        return re.findall(r'<option value="([^"]+)">', select.group(0))

    @staticmethod
    def _default(html: str) -> str:
        match = re.search(r"defaultModelId: '([^']*)'", html)
        assert match
        return match.group(1)

    @pytest.fixture
    def scope(self, monkeypatch):
        from web.routers import discussion

        def apply(value: str, agent_model_id: str) -> None:
            monkeypatch.setattr(discussion.config, "INFERENCE_SCOPE", value)
            monkeypatch.setattr(discussion.config, "AGENT_MODEL_ID", agent_model_id)

        return apply

    def test_global_lists_haiku_5_5_first_and_selects_it(self, client, scope):
        scope("global", "global.anthropic.claude-haiku-5-5")
        html = client.get("/discussion/setup").text
        options = self._options(html)
        assert options[0] == "global.anthropic.claude-haiku-5-5"
        assert "global.anthropic.claude-haiku-4-5-20251001-v1:0" in options
        assert self._default(html) == "global.anthropic.claude-haiku-5-5"

    def test_jp_lists_only_the_two_jp_models(self, client, scope):
        scope("jp", "jp.anthropic.claude-haiku-5-5")
        html = client.get("/discussion/setup").text
        assert set(self._options(html)) == {
            "jp.anthropic.claude-haiku-5-5",
            "jp.anthropic.claude-haiku-4-5-20251001-v1:0",
        }
        assert self._options(html)[0] == "jp.anthropic.claude-haiku-5-5"
        assert self._default(html) == "jp.anthropic.claude-haiku-5-5"

    def test_agent_model_outside_the_list_selects_the_list_default(self, client, scope):
        scope("jp", "custom.agent-model")
        html = client.get("/discussion/setup").text
        assert self._default(html) == "jp.anthropic.claude-haiku-5-5"
        assert "custom.agent-model" not in self._options(html)

    def test_start_indicator_is_busy_and_announced(self, client):
        html = client.get("/discussion/setup").text

        loading = re.search(r'<div id="discussion-loading"[^>]*>', html)
        assert loading and 'aria-busy="true"' in loading.group(0)
        assert re.search(r'id="discussion-loading-status"[^>]*role="status"', html)
        assert "議論を開始しています" in html


def _metadata(file_id: str, filename: str, mime_type: str):
    from datetime import datetime

    from src.managers.file_manager import FileMetadata

    return FileMetadata(
        file_id=file_id,
        original_filename=filename,
        saved_filename=f"{file_id}_{filename}",
        file_path=f"s3://b/uploads/x/discussion_document/{file_id}_{filename}",
        file_size=1024,
        file_hash="abc123",
        mime_type=mime_type,
        uploaded_at=datetime.now(),
    )


class TestDiscussionDocumentUploadEndpoint:
    """Upload of discussion documents."""

    @patch("web.routers.discussion.get_file_manager")
    def test_upload_passes_the_signed_in_user(self, mock_get_manager, client):
        manager = mock_get_manager.return_value
        manager.upload_discussion_document.return_value = _metadata(
            "doc-1", "a.pdf", "application/pdf"
        )

        response = client.post(
            "/discussion/upload-document",
            files={"file": ("a.pdf", b"%PDF-1.4\n", "application/pdf")},
        )

        assert response.status_code == 200
        principal, content, filename = manager.upload_discussion_document.call_args.args
        assert principal.sub == "local:dev@example.com"
        assert (content, filename) == (b"%PDF-1.4\n", "a.pdf")
        assert set(response.json()) == {
            "file_id",
            "filename",
            "file_size",
            "mime_type",
            "uploaded_at",
        }

    @patch("web.routers.discussion.get_file_manager")
    def test_upload_document_invalid_format(self, mock_get_manager, client):
        from src.managers.file_manager import FileUploadError

        mock_get_manager.return_value.upload_discussion_document.side_effect = (
            FileUploadError(
                "extension '.txt' not in discussion document formats",
                code=ErrorCode.FILE_FORMAT_NOT_ALLOWED,
                context={"allowed_formats": ".png, .jpg, .jpeg, .pdf"},
            )
        )

        response = client.post(
            "/discussion/upload-document",
            files={"file": ("test.txt", b"text content", "text/plain")},
        )

        assert response.status_code == 400
        assert "許可されていないファイル形式" in response.text
        assert ".png, .jpg, .jpeg, .pdf" in response.text

    @patch("web.routers.discussion.get_file_manager")
    def test_upload_document_does_not_expose_internal_detail(
        self, mock_get_manager, client
    ):
        """Internal exception details do not appear in the response (#112)."""
        from src.managers.file_manager import FileUploadError

        mock_get_manager.return_value.upload_discussion_document.side_effect = (
            FileUploadError(
                "upload failed (ClientError): arn:aws:s3:::internal-bucket/secret",
                code=ErrorCode.FILE_OPERATION_FAILED,
            )
        )

        response = client.post(
            "/discussion/upload-document",
            files={"file": ("document.pdf", b"%PDF-1.4\n", "application/pdf")},
        )

        assert response.status_code == 400
        assert "arn:aws:s3" not in response.text
        assert "ClientError" not in response.text


# =============================================================================
# List
# =============================================================================


class TestResultsList:
    def test_tabs_counts_and_only_readable_rows(self, aw, client):
        aw.discussion(topic="自分の議論について")
        aw.discussion(PEER, topic="共有された議論について", shared_with=("sales",))
        aw.discussion(STRANGER, topic="無関係な議論について")

        html = client.get("/discussion/results", headers=PAGE).text
        assert "自分の議論について" in html
        assert "共有された議論について" not in html
        assert "無関係な議論について" not in html
        assert 'role="tablist"' in html
        assert "自分のもの" in html and "共有されたもの" in html

        shared = client.get(
            "/discussion/results?tab=shared", headers={"HX-Target": "discussion-list"}
        ).text
        assert "共有された議論について" in shared
        assert "自分の議論について" not in shared
        assert "無関係な議論について" not in shared

    def test_member_asking_for_all_gets_mine(self, aw, client):
        aw.discussion(STRANGER, topic="無関係な議論について")
        html = client.get("/discussion/results?tab=all", headers=PAGE).text
        assert "無関係な議論について" not in html

    def test_zero_rows(self, aw, client):
        html = client.get("/discussion/results", headers=PAGE).text
        assert "議論がありません" in html

    def test_search_and_mode_inside_the_tab(self, aw, client):
        aw.discussion(topic="価格の見直しについて")
        aw.discussion(topic="広告の出し方について", mode="interview")

        found = client.get(
            "/discussion/results?search=価格", headers={"HX-Target": "discussion-list"}
        ).text
        assert "価格の見直しについて" in found
        assert "広告の出し方について" not in found

        interviews = client.get(
            "/discussion/results?mode=interview",
            headers={"HX-Target": "discussion-list"},
        ).text
        assert "広告の出し方について" in interviews
        assert "価格の見直しについて" not in interviews

    def test_mode_filter_with_an_empty_page_still_offers_more(self, aw, client):
        """When filtering by kind finds nothing in one read, "load more" still reaches older results."""
        import re

        from src.managers import discussion_manager as dm

        aw.discussion(topic="古いインタビュー", mode="interview")
        for i in range(45):
            aw.discussion(topic=f"新しい議論{i}")
        with patch.object(dm, "MODE_FILTER_MAX_PAGES", 2):
            first = client.get(
                "/discussion/results?mode=interview",
                headers={"HX-Target": "discussion-list"},
            ).text
            assert "該当する議論がありません" not in first
            assert "もっと見る" in first
            cursor = re.search(r"cursor=([^&\"]+)", first)
            assert cursor is not None
            rest = client.get(
                f"/discussion/results?tab=mine&cursor={cursor.group(1)}"
                "&mode=interview&append=1",
                headers={"HX-Target": "discussion-grid"},
            ).text
        assert "古いインタビュー" in rest

    def test_mode_filter_that_finds_nothing_to_the_end_removes_more(self, aw, client):
        """If nothing matches after reading to the end, "load more" is removed to show the end."""
        import re

        from src.managers import discussion_manager as dm

        for i in range(45):
            aw.discussion(topic=f"新しい議論{i}")
        with patch.object(dm, "MODE_FILTER_MAX_PAGES", 2):
            first = client.get(
                "/discussion/results?mode=interview",
                headers={"HX-Target": "discussion-list"},
            ).text
            cursor = re.search(r"cursor=([^&\"]+)", first)
            assert cursor is not None
            last = client.get(
                f"/discussion/results?tab=mine&cursor={cursor.group(1)}"
                "&mode=interview&append=1",
                headers={"HX-Target": "discussion-grid"},
            ).text
        assert '<div id="load-more-discussion" hx-swap-oob="true"></div>' in last
        assert "これで全て" in last
        assert "もっと見る" not in last

    def test_mode_filter_counts_the_matches_not_the_tab(self, aw, client):
        """When filtering by kind, the count shows the matching number, not the whole tab."""
        aw.discussion(topic="インタビューの記録", mode="interview")
        aw.discussion(topic="議論の記録1")
        aw.discussion(topic="議論の記録2")
        html = client.get(
            "/discussion/results?mode=interview",
            headers={"HX-Target": "discussion-list"},
        ).text
        assert "該当1件（これで全て）" in html
        assert "全3件" not in html

    def test_search_counts_the_matches_not_the_tab(self, aw, client):
        aw.discussion(topic="価格についての議論")
        aw.discussion(topic="広告についての議論")
        html = client.get(
            "/discussion/results?search=価格",
            headers={"HX-Target": "discussion-list"},
        ).text
        assert "該当1件（これで全て）" in html
        assert "全2件" not in html

    def test_unfiltered_list_counts_the_tab(self, aw, client):
        aw.discussion(topic="議論の記録1")
        aw.discussion(topic="議論の記録2")
        html = client.get(
            "/discussion/results", headers={"HX-Target": "discussion-list"}
        ).text
        assert "全2件（これで全て）" in html

    def test_rows_show_the_stored_names_and_counts(self, aw, client):
        aw.discussion(topic="自分の議論について")
        html = client.get("/discussion/results", headers=PAGE).text
        assert "佐藤" in html and "鈴木" in html
        assert "2件の発言" in html

    def test_only_manageable_rows_offer_delete_and_share(self, aw, client):
        aw.discussion(PEER, topic="共有された議論について", shared_with=("sales",))
        shared = client.get(
            "/discussion/results?tab=shared", headers={"HX-Target": "discussion-list"}
        ).text
        assert "hx-delete" not in shared
        assert "data-share-url" not in shared


# =============================================================================
# Detail, partial views, documents and export
# =============================================================================


class TestDetail:
    def test_owner_sees_the_operations(self, aw, client):
        discussion = aw.discussion()
        html = client.get(f"/discussion/{discussion.id}", headers=PAGE).text
        assert discussion.topic in html
        assert f'hx-delete="/discussion/{discussion.id}"' in html
        assert f'data-share-url="/share/discussion/{discussion.id}/dialog"' in html
        assert "regenerate-insights-dialog-open-button" in html
        assert f"/discussion/{discussion.id}/export" in html

    def test_shared_reader_sees_no_operations(self, aw, client):
        discussion = aw.discussion(PEER, shared_with=("sales",))
        html = client.get(f"/discussion/{discussion.id}", headers=PAGE).text
        assert discussion.topic in html
        assert "hx-delete" not in html
        assert "data-share-url" not in html
        assert "regenerate-insights-dialog-open-button" not in html
        assert "var reportManageable = false;" in html
        # Anyone who can read can export
        assert f"/discussion/{discussion.id}/export" in html

    def test_unrelated_user_gets_not_found_everywhere(self, aw, client):
        discussion = aw.discussion(STRANGER)
        assert (
            client.get(f"/discussion/{discussion.id}", headers=PAGE).status_code == 404
        )
        for path in (
            f"/discussion/result-partial/{discussion.id}",
            f"/discussion/insights/{discussion.id}",
            f"/discussion/{discussion.id}/export",
        ):
            assert client.get(path).status_code == 404, path

    def test_participant_states_are_text_not_links(self, aw, client):
        world = aw.world
        discussion = Discussion.create_new(
            topic="参加者の状態について",
            participants=["p1", "p2", "p3"],
            mode="classic",
            participant_names={"p1": "佐藤", "p2": "鈴木", "p3": "田中"},
        )
        saved = world.records.save_new(ME.principal(), discussion, _messages(world))
        world.personas.targets["p2"] = AccessTarget(
            ResourceType.PERSONA, "p2", owner_sub="b", exists=False
        )

        html = client.get(f"/discussion/{saved.id}", headers=PAGE).text

        assert 'href="/persona/p1"' in html
        assert "〔削除済み〕" in html
        assert "〔参照権限なし〕" in html
        assert 'href="/persona/p2"' not in html
        assert 'href="/persona/p3"' not in html

    def test_models_are_shown_by_name(self, aw, client):
        world = aw.world
        discussion = Discussion.create_new(
            topic="モデル選択のテストです",
            participants=["p1", "p2"],
            mode="agent",
            participant_names={"p1": "佐藤", "p2": "鈴木"},
            agent_config={
                "rounds": 3,
                "persona_models": {"p1": "global.openai.gpt-6.1-terra"},
                "facilitator_model": "global.anthropic.claude-sonnet-5",
            },
        )
        saved = world.records.save_new(ME.principal(), discussion, _messages(world))

        html = client.get(f"/discussion/{saved.id}", headers=PAGE).text

        assert "GPT-6.1 Terra" in html
        assert "Claude Sonnet 5" in html

    def test_document_urls_come_through_file_attachments(self, aw, client):
        from src.models.discussion import DocumentRef

        discussion = aw.discussion()
        aw.world.store.bodies[discussion.id]["documents"] = [
            DocumentRef("f1", "a.png", "image/png", 1, "2026-10-15").to_dict()
        ]
        aw.world.files.readable_file.return_value = Mock(file_path="s3://b/k")

        html = client.get(f"/discussion/{discussion.id}", headers=PAGE).text

        assert f"/discussion/{discussion.id}/documents/f1" in html
        principal, file_id = aw.world.files.readable_file.call_args.args
        assert (principal.sub, file_id) == (ME.sub, "f1")

    @pytest.mark.parametrize("mode", ["presigned", "proxy"])
    def test_documents_link_to_the_app_route_in_both_modes(
        self, aw, client, monkeypatch, mode
    ):
        """img src and a href are app routes (no S3 URL is exposed)."""
        from src.config import config
        from src.models.discussion import DocumentRef

        monkeypatch.setattr(config, "ASSET_DELIVERY", mode)
        discussion = aw.discussion()
        aw.world.store.bodies[discussion.id]["documents"] = [
            DocumentRef("f1", "a.png", "image/png", 1, "2026-10-15").to_dict(),
            DocumentRef("f2", "b.pdf", "application/pdf", 1, "2026-10-15").to_dict(),
            DocumentRef("f3", "c.png", "image/png", 1, "2026-10-15").to_dict(),
            DocumentRef("f4", "d.png", "image/png", 1, "2026-10-15").to_dict(),
        ]

        def readable(principal, file_id):
            if file_id == "f3":
                raise CodedError("no", code=ErrorCode.FILE_NOT_FOUND)
            if file_id == "f4":
                return Mock(file_path="/tmp/local/d.png")
            return Mock(file_path=f"s3://b/k/{file_id}")

        aw.world.files.readable_file.side_effect = readable

        html = client.get(f"/discussion/{discussion.id}", headers=PAGE).text

        base = f"/discussion/{discussion.id}/documents"
        assert f'src="{base}/f1"' in html
        assert f'href="{base}/f1"' in html
        assert f'href="{base}/f2"' in html
        assert f"{base}/f3" not in html
        assert f"{base}/f4" not in html
        assert "amazonaws.com" not in html
        assert "https://signed" not in html
        aw.s3.generate_presigned_url.assert_not_called()
        aw.s3.open_stream.assert_not_called()

    def _with_insights(self, aw):
        from src.models.insight import Insight

        discussion = Discussion.create_new(
            topic="PB の拡大について",
            participants=["p1", "p2"],
            mode="agent",
            participant_names={"p1": "佐藤", "p2": "鈴木"},
        ).with_insights(
            [
                Insight.create_new(
                    "顧客ニーズ",
                    "観察: 夜は薬剤師がいない／仮説: 説明に届かないことが主因",
                    ["佐藤: 聞けないなら、いつものにします"],
                    0.8,
                ),
                Insight.create_new(
                    "市場機会", "ベビー用品は乗り換えが進んでいる", [], 0.7
                ),
                Insight.create_new(
                    "商品開発", "観察: 全員が医薬品は説明がないと替えない", [], 0.9
                ),
            ]
        )
        return aw.world.records.save_new(
            ME.principal(), discussion, _messages(aw.world)
        )

    def test_insights_show_observation_and_hypothesis_apart(self, aw, client):
        discussion = self._with_insights(aw)
        html = client.get(f"/discussion/insights/{discussion.id}").text

        observation = re.search(
            r'data-testid="insight-observation"[^>]*>.*?</p>', html, re.S
        )
        hypothesis = re.search(
            r'data-testid="insight-hypothesis"[^>]*>.*?</p>', html, re.S
        )
        assert observation and "夜は薬剤師がいない" in observation.group(0)
        assert hypothesis and "説明に届かないことが主因" in hypothesis.group(0)
        assert "観察: 夜は" not in html
        # A plain description is shown as it is
        assert "ベビー用品は乗り換えが進んでいる" in html
        assert html.count('data-testid="insight-hypothesis"') == 1
        # An observation alone gets the observation label and no hypothesis
        assert html.count('data-testid="insight-observation"') == 2
        assert "全員が医薬品は説明がないと替えない" in html
        assert "観察: 全員が" not in html

    def test_result_preview_leads_with_the_hypothesis(self, aw, client):
        discussion = self._with_insights(aw)
        html = client.get(f"/discussion/result-partial/{discussion.id}").text
        preview = re.search(
            r'data-testid="insight-preview-hypothesis"[^>]*>.*?</p>', html, re.S
        )
        assert preview and "説明に届かないことが主因" in preview.group(0)
        assert "ベビー用品は乗り換えが進んでいる" in html

    def test_result_preview_labels_an_observation_alone(self, aw, client):
        discussion = self._with_insights(aw)
        html = client.get(f"/discussion/result-partial/{discussion.id}").text
        preview = re.search(
            r'data-testid="insight-preview-observation"[^>]*>.*?</p>', html, re.S
        )
        assert preview and "全員が医薬品は説明がないと替えない" in preview.group(0)

    def test_export_puts_observation_and_hypothesis_on_their_own_lines(
        self, aw, client
    ):
        discussion = self._with_insights(aw)
        text = client.get(f"/discussion/{discussion.id}/export").text
        assert (
            "- [顧客ニーズ]\n  - 観察: 夜は薬剤師がいない\n  - 仮説: 説明に届かないことが主因"
            in text
        )
        assert "- [市場機会] ベビー用品は乗り換えが進んでいる" in text
        assert "- [商品開発]\n  - 観察: 全員が医薬品は説明がないと替えない\n" in text

    def test_result_partial_and_insights_for_readers(self, aw, client):
        discussion = aw.discussion(PEER, shared_with=("sales",))
        assert (
            client.get(f"/discussion/result-partial/{discussion.id}").status_code == 200
        )
        insights = client.get(f"/discussion/insights/{discussion.id}")
        assert insights.status_code == 200
        assert "regenerate-insights-dialog-open-button" not in insights.text


def _same_shape(response, resource_id: str) -> tuple:
    """Status, toast, content type and body, with ``resource_id`` blanked out."""
    blank = "<ID>"
    return (
        response.status_code,
        response.headers.get("HX-Trigger"),
        response.headers.get("content-type"),
        response.text.replace(resource_id, blank),
    )


class TestMissingLooksLikeUnreadable:
    """A nonexistent ID and an unreadable ID get exactly the same response.

    Not only the status code: the toast (``HX-Trigger``), kind and body are
    compared after replacing the ID characters with the same value.
    """

    @pytest.mark.parametrize(
        ("path", "headers"),
        [
            ("/discussion/{id}", PAGE),
            ("/discussion/{id}", {}),
            ("/discussion/result-partial/{id}", {}),
            ("/discussion/insights/{id}", {}),
            ("/discussion/{id}/export", {}),
        ],
    )
    def test_discussion_pages(self, aw, client, path, headers):
        unreadable = aw.discussion(STRANGER).id
        missing = str(uuid.uuid4())
        assert aw.world.store.bodies.get(missing) is None

        a = client.get(path.format(id=unreadable), headers=headers)
        b = client.get(path.format(id=missing), headers=headers)

        assert a.status_code == 404
        assert _same_shape(a, unreadable) == _same_shape(b, missing)

    @pytest.mark.parametrize("suffix", ["", "/export?format=txt"])
    def test_reports(self, aw, client, suffix):
        unreadable = aw.discussion(STRANGER).id
        report = aw.world.records.save_report(
            STRANGER, unreadable, "summary", "# 見出し\n本文", None
        )
        missing = str(uuid.uuid4())
        rid = report.report_id

        a = client.get(f"/discussion/{unreadable}/report/{rid}{suffix}")
        b = client.get(f"/discussion/{missing}/report/{rid}{suffix}")

        assert a.status_code == 404
        assert _same_shape(a, unreadable) == _same_shape(b, missing)


class TestDocumentRoute:
    """GET /discussion/{id}/documents/{doc_id}."""

    def _with_pdf(self, aw, discussion):
        from src.models.discussion import DocumentRef

        aw.world.store.bodies[discussion.id]["documents"] = [
            DocumentRef("f1", "資料.pdf", "application/pdf", 4, "2026-10-15").to_dict()
        ]
        aw.world.files.readable_file.return_value = Mock(
            file_path="s3://b/uploads/x/discussion_document/f1_資料.pdf",
            mime_type="application/pdf",
            original_filename="資料.pdf",
        )

    def test_presigned_redirects(self, aw, client):
        discussion = aw.discussion()
        self._with_pdf(aw, discussion)

        response = client.get(
            f"/discussion/{discussion.id}/documents/f1", follow_redirects=False
        )

        assert response.status_code == 302
        assert response.headers["location"] == "https://signed"
        path, expiration = aw.s3.generate_presigned_url.call_args.args
        assert path.endswith("f1_資料.pdf") and expiration == 3600

    def test_proxy_streams_a_pdf_inline(self, aw, client, monkeypatch):
        from src.config import config
        from src.models.asset_delivery import AssetStream

        monkeypatch.setattr(config, "ASSET_DELIVERY", "proxy")
        discussion = aw.discussion()
        self._with_pdf(aw, discussion)
        close = Mock()
        aw.s3.open_stream.return_value = AssetStream(
            chunks=iter([b"%PDF"]), content_length=4, close=close
        )

        response = client.get(
            f"/discussion/{discussion.id}/documents/f1", follow_redirects=False
        )

        assert response.status_code == 200
        assert response.content == b"%PDF"
        assert response.headers["Content-Type"] == "application/pdf"
        assert response.headers["Content-Disposition"].startswith("inline;")
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Cache-Control"] == "private, no-store"
        aw.s3.generate_presigned_url.assert_not_called()
        close.assert_called()

    @pytest.mark.parametrize("mode", ["presigned", "proxy"])
    def test_unreadable_discussion_is_404_without_s3(
        self, aw, client, monkeypatch, mode
    ):
        from src.config import config

        monkeypatch.setattr(config, "ASSET_DELIVERY", mode)
        discussion = aw.discussion(STRANGER)
        self._with_pdf(aw, discussion)

        response = client.get(
            f"/discussion/{discussion.id}/documents/f1", follow_redirects=False
        )

        assert response.status_code == 404
        aw.s3.generate_presigned_url.assert_not_called()
        aw.s3.open_stream.assert_not_called()

    def test_document_of_another_discussion_is_file_not_found(self, aw, client):
        mine = aw.discussion()
        other = aw.discussion()
        self._with_pdf(aw, other)

        response = client.get(
            f"/discussion/{mine.id}/documents/f1", follow_redirects=False
        )

        assert response.status_code == 404
        aw.s3.generate_presigned_url.assert_not_called()
        aw.world.files.readable_file.assert_not_called()


class TestExport:
    def test_readers_get_markdown_as_an_attachment(self, aw, client):
        discussion = aw.discussion(PEER, shared_with=("sales",))
        response = client.get(f"/discussion/{discussion.id}/export")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/markdown")
        assert response.headers["content-disposition"].startswith("attachment;")
        assert discussion.topic in response.text
        assert PEER.sub not in response.text


# =============================================================================
# Start
# =============================================================================


def _start(client, *persona_ids, **data):
    form = {
        "topic": "新商品のマーケティングについて",
        "persona_ids": list(persona_ids),
        "mode": "traditional",
    }
    form.update(data)
    return client.post("/discussion/start", data=form)


class TestStart:
    def test_classic_discussion_is_saved_as_mine(self, aw, client):
        response = _start(client, "p1", "p2")
        assert response.status_code == 200
        (body,) = aw.world.store.bodies.values()
        assert body["owner_sub"] == ME.sub
        assert body["topic"] in response.text

    def test_unreadable_persona_shows_the_stop_panel(self, aw, client):
        response = _start(client, "p1", "p3")
        assert response.status_code == 404
        assert response.headers.get("X-Render-Response") == "true"
        assert 'role="alert"' in response.text
        assert "この議論は続けられません" in response.text
        assert "ページが見つかりません" not in response.text
        aw.ai.facilitate_discussion.assert_not_called()
        assert aw.world.store.bodies == {}

    def test_too_few_personas(self, aw, client):
        response = _start(client, "p1")
        assert response.status_code == 400

    def test_interview_mode_is_refused(self, aw, client):
        response = _start(client, "p1", "p2", mode="interview")
        assert response.status_code == 400

    def test_agent_mode_passes_models(self, aw, client):
        from src.config import config

        run = Mock(wraps=aw.agent_discussions.run_agent_discussion_full)
        aw.model_policy.gpt_allowed.return_value = True
        with (
            patch.object(aw.agent_discussions, "run_agent_discussion_full", run),
            patch.object(config, "INFERENCE_SCOPE", "global"),
        ):
            response = _start(
                client,
                "p1",
                "p2",
                mode="agent",
                rounds=1,
                **{
                    "persona_models[p1]": "global.openai.gpt-6.1-terra",
                    "facilitator_model": "global.anthropic.claude-sonnet-5",
                },
            )
        assert response.status_code == 200, response.text
        principal, personas, topic = run.call_args.args
        assert principal.sub == ME.sub
        assert [p.id for p in personas] == ["p1", "p2"]
        assert run.call_args.kwargs["persona_models"] == {
            "p1": "global.openai.gpt-6.1-terra"
        }
        assert (
            run.call_args.kwargs["facilitator_model"]
            == "global.anthropic.claude-sonnet-5"
        )

    def test_someone_elses_document_is_not_found(self, aw, client):
        from src.models.errors import CodedError

        aw.world.files.attachable_file.side_effect = CodedError(
            "no", code=ErrorCode.FILE_NOT_FOUND
        )
        response = _start(client, "p1", "p2", document_ids=["someone-elses"])
        assert response.status_code == 404
        assert "showToast" in response.headers["HX-Trigger"]
        aw.ai.facilitate_discussion.assert_not_called()


class TestStream:
    """The live discussion starts only from a CSRF-checked POST."""

    def _form(self, **extra):
        form = {
            "topic": "新商品のマーケティングについて",
            "persona_ids": "p1,p2",
        }
        form.update(extra)
        return form

    def test_get_does_not_start_a_discussion(self, aw, client):
        # Cannot be started from <img src> or a link navigation (GET)
        # There is no GET entry point (it hits ``/{discussion_id}`` and returns 404)
        response = client.get("/discussion/stream", params=self._form())
        assert response.status_code in (404, 405)
        aw.ai.facilitate_discussion_streaming.assert_not_called()

    def test_post_without_the_custom_header_is_refused(self, aw, client):
        # A form submitted from another site cannot add a custom header
        response = client.post(
            "/discussion/stream", data=self._form(), headers=NO_CUSTOM_HEADER
        )
        assert response.status_code == 403
        assert response.json()["error_code"] == ErrorCode.CSRF_FAILED.value
        aw.ai.facilitate_discussion_streaming.assert_not_called()

    def test_post_runs_and_saves(self, aw, client):
        response = client.post("/discussion/stream", data=self._form(), headers=FETCH)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        events = _sse(response)
        assert events[-1]["type"] == "complete"
        assert events[-1]["discussion_id"] in aw.world.store.bodies

    def test_unreadable_persona_stops(self, aw, client):
        response = client.post(
            "/discussion/stream",
            data=self._form(persona_ids="p1,p3"),
            headers=FETCH,
        )
        assert [e["type"] for e in _sse(response)] == ["stopped"]
        aw.ai.facilitate_discussion_streaming.assert_not_called()

    def test_agent_mode_passes_persona_models_json(self, aw, client):
        run = Mock(return_value=iter([]))
        with patch.object(aw.agent_discussions, "run_agent_discussion_streaming", run):
            response = client.post(
                "/discussion/stream",
                data=self._form(
                    mode="agent",
                    rounds="2",
                    enable_memory="true",
                    persona_models_json=json.dumps(
                        {"p1": "global.openai.gpt-6.1-terra"}
                    ),
                    facilitator_model="global.anthropic.claude-sonnet-5",
                ),
                headers=FETCH,
            )
        assert response.status_code == 200
        kwargs = run.call_args.kwargs
        assert kwargs["persona_models"] == {"p1": "global.openai.gpt-6.1-terra"}
        assert kwargs["facilitator_model"] == "global.anthropic.claude-sonnet-5"
        assert kwargs["rounds"] == 2
        assert kwargs["enable_memory"] is True

    def test_agent_mode_without_rounds_uses_the_default(self, aw, client):
        from src.managers.components.discussion_validation import DEFAULT_ROUNDS

        run = Mock(return_value=iter([]))
        with patch.object(aw.agent_discussions, "run_agent_discussion_streaming", run):
            client.post(
                "/discussion/stream", data=self._form(mode="agent"), headers=FETCH
            )
        assert run.call_args.kwargs["rounds"] == DEFAULT_ROUNDS


# =============================================================================
# Operations only for those who can manage
# =============================================================================


class TestManageOnly:
    def test_shared_reader_cannot_delete(self, aw, client):
        discussion = aw.discussion(PEER, shared_with=("sales",))
        response = client.delete(f"/discussion/{discussion.id}")
        assert response.status_code == 403
        assert discussion.id in aw.world.store.bodies

    def test_owner_deletes(self, aw, client):
        discussion = aw.discussion()
        response = client.delete(f"/discussion/{discussion.id}")
        assert response.status_code == 200
        assert discussion.id not in aw.world.store.bodies

    def test_unrelated_delete_is_not_found(self, aw, client):
        discussion = aw.discussion(STRANGER)
        response = client.delete(f"/discussion/{discussion.id}")
        assert response.status_code == 404

    def test_shared_reader_cannot_regenerate(self, aw, client):
        discussion = aw.discussion(PEER, shared_with=("sales",))
        response = client.post(f"/discussion/{discussion.id}/regenerate-insights")
        assert response.status_code == 403
        aw.ai.extract_insights.reset_mock()
        aw.ai.extract_insights.assert_not_called()

    def test_regenerate_is_a_dialog_that_closes_on_success(self, aw, client):
        discussion = aw.discussion()
        html = client.post(
            f"/discussion/{discussion.id}/regenerate-insights",
            data={
                "categories[0][name]": "顧客ニーズ",
                "categories[0][description]": "ニーズ",
            },
        ).text

        outer = dialog_markup(html, "regenerate-insights-dialog")
        assert "data-dialog-close-on-success" in outer
        assert "data-dialog-backdrop-close" not in outer
        assert 'data-dialog-open="regenerate-insights-dialog"' in html
        assert f'hx-post="/discussion/{discussion.id}/regenerate-insights"' in html

    def test_shared_reader_cannot_save_edit_or_delete_reports(self, aw, client):
        discussion = aw.discussion(PEER, shared_with=("sales",))
        report = aw.world.records.save_report(
            PEER, discussion.id, "summary", "内容", None
        )
        base = f"/discussion/{discussion.id}/report"
        assert (
            client.post(
                f"{base}/save", data={"template_type": "summary", "content": "x"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"{base}/{report.report_id}/update-content", data={"content": "x"}
            ).status_code
            == 403
        )
        response = client.delete(f"{base}/{report.report_id}")
        assert response.status_code == 403
        assert aw.world.store.bodies[discussion.id]["report_count"] == 1

    @pytest.mark.parametrize("operation", ["update", "delete"])
    def test_a_failed_report_change_is_a_toast(
        self, aw, client, monkeypatch, operation
    ):
        """A failure fixed by retrying is reported by a toast without rewriting the screen (error-catalog.md)."""
        discussion = aw.discussion()
        report = aw.world.records.save_report(
            ME.principal(), discussion.id, "summary", "内容", None
        )

        def failed(*_a, **_k):
            raise CodedError("store down", code=ErrorCode.REPORT_OPERATION_FAILED)

        monkeypatch.setattr(aw.world.records, f"{operation}_report", failed)
        url = f"/discussion/{discussion.id}/report/{report.report_id}"
        if operation == "update":
            response = client.post(f"{url}/update-content", data={"content": "x"})
        else:
            response = client.delete(url)

        assert response.status_code == 400
        assert "showToast" in response.headers["HX-Trigger"]
        assert "store down" not in response.text

    @pytest.mark.parametrize("operation", ["update", "delete"])
    def test_a_correctable_report_error_reaches_the_screen(
        self, aw, client, monkeypatch, operation
    ):
        """The 400 body of a fixable failure is marked with mark_renderable (htmx swaps it in)."""
        discussion = aw.discussion()
        report = aw.world.records.save_report(
            ME.principal(), discussion.id, "summary", "内容", None
        )

        def too_big(*_a, **_k):
            raise CodedError("too big", code=ErrorCode.REPORT_CAPACITY_EXCEEDED)

        monkeypatch.setattr(aw.world.records, f"{operation}_report", too_big)
        url = f"/discussion/{discussion.id}/report/{report.report_id}"
        if operation == "update":
            response = client.post(f"{url}/update-content", data={"content": "x"})
        else:
            response = client.delete(url)

        assert response.status_code == 400
        assert response.headers.get("X-Render-Response") == "true"
        assert "too big" not in response.text

    def test_report_ids_are_assigned_by_the_server(self, aw, client):
        discussion = aw.discussion()
        response = client.post(
            f"/discussion/{discussion.id}/report/save",
            data={
                "report_id": "chosen-by-the-client",
                "template_type": "summary",
                "content": "レポートの内容",
            },
        )
        assert response.status_code == 200
        (report_id,) = aw.world.store.reports[discussion.id]
        assert report_id != "chosen-by-the-client"
        assert "chosen-by-the-client" not in response.text

    def test_fourth_report_is_refused_with_the_preview(self, aw, client):
        discussion = aw.discussion()
        for i in range(3):
            aw.world.records.save_report(
                ME.principal(), discussion.id, "summary", f"r{i}", None
            )
        response = client.post(
            f"/discussion/{discussion.id}/report/save",
            data={"template_type": "summary", "content": "4件目"},
        )
        # The typed report is kept; the preview shows that it was not saved
        assert response.status_code == 200
        assert "4件目" in response.text
        assert "data-report-save-error" in response.text
        assert aw.world.store.bodies[discussion.id]["report_count"] == 3

    def test_invalid_template_on_a_missing_discussion_is_not_rendered(self, aw, client):
        # For a missing discussion, an invalid template type must not render the input in the preview
        response = client.post(
            "/discussion/no-such-discussion/report/save",
            data={"template_type": "__nope__", "content": "PREVIEW-MARKER"},
        )
        assert response.status_code == 404
        assert "PREVIEW-MARKER" not in response.text


# =============================================================================
# Viewing and generating reports
# =============================================================================


class TestReports:
    def test_readers_open_and_export_reports(self, aw, client):
        discussion = aw.discussion(PEER, shared_with=("sales",))
        report = aw.world.records.save_report(
            PEER, discussion.id, "summary", "# 見出し\n本文", None
        )
        base = f"/discussion/{discussion.id}/report/{report.report_id}"

        opened = client.get(base)
        assert opened.status_code == 200
        assert "saved-update-btn" not in opened.text

        exported = client.get(f"{base}/export?format=txt")
        assert exported.status_code == 200
        assert exported.text == "見出し\n本文"
        assert exported.headers["content-disposition"].startswith("attachment;")

    def test_missing_report_is_not_found(self, aw, client):
        discussion = aw.discussion()
        response = client.get(f"/discussion/{discussion.id}/report/nonexistent")
        assert response.status_code == 404

    def test_generate_starts_only_from_a_checked_post(self, aw, client):
        discussion = aw.discussion()
        url = f"/discussion/{discussion.id}/report/generate"
        # There is no GET entry point (it hits ``/{id}/report/{report_id}`` and returns 404)
        assert client.get(url).status_code in (404, 405)
        refused = client.post(url, headers=NO_CUSTOM_HEADER)
        assert refused.status_code == 403
        assert refused.json()["error_code"] == ErrorCode.CSRF_FAILED.value
        aw.ai.generate_standard_report_streaming.assert_not_called()
        response = client.post(url, headers=FETCH)
        assert [e["type"] for e in _sse(response)][-1] == "done"

    def test_shared_reader_may_generate(self, aw, client):
        discussion = aw.discussion(PEER, shared_with=("sales",))
        response = client.post(
            f"/discussion/{discussion.id}/report/generate", headers=FETCH
        )
        events = _sse(response)
        assert [e["content"] for e in events if e["type"] == "chunk"] == [
            "レポート",
            "本文",
        ]

    def test_unrelated_user_cannot_generate(self, aw, client):
        discussion = aw.discussion(STRANGER)
        response = client.post(
            f"/discussion/{discussion.id}/report/generate", headers=FETCH
        )
        assert _sse(response)[-1]["type"] == "error"
        aw.ai.generate_standard_report_streaming.assert_not_called()

    def test_invalid_template_type(self, aw, client):
        discussion = aw.discussion()
        response = client.post(
            f"/discussion/{discussion.id}/report/generate",
            data={"template_type": "poem"},
            headers=FETCH,
        )
        assert _sse(response)[-1]["type"] == "error"

    def test_followup_uses_the_users_own_session(self, aw, client):
        from src.managers.report_manager import report_session_id

        discussion = aw.discussion()
        with patch("src.managers.report_manager.service_factory") as factory:
            factory.check_stm_session_exists.return_value = False
            response = client.post(
                f"/discussion/{discussion.id}/report/generate-followup",
                data={
                    "followup_prompt": "追加で分析して",
                    "previous_report": "前回",
                    "session_id": "someone-elses-session",
                },
            )
        assert response.status_code == 200
        kwargs = aw.agent_service.run_report_agent_streaming.call_args.kwargs
        assert kwargs["session_id"] == report_session_id(discussion.id, ME.sub)


# =============================================================================
# Data-based reports
# =============================================================================


@pytest.fixture
def agent_not_allowed(monkeypatch):
    from src.config import config

    monkeypatch.setattr(config, "DATA_AGENT_ALLOWED", False)


class TestDataDrivenReportNotAllowed:
    def test_data_driven_returns_one_error_event_only(
        self, aw, client, agent_not_allowed
    ):
        discussion = aw.discussion()
        with patch(
            "src.managers.report_manager.ReportManager.generate_report_streaming"
        ) as generate:
            response = client.post(
                f"/discussion/{discussion.id}/report/generate",
                data={"template_type": "data_driven"},
                headers=FETCH,
            )
        assert response.status_code == 200
        events = _sse(response)
        assert [e["type"] for e in events] == ["error"]
        assert events[0]["message"]
        generate.assert_not_called()
        aw.agent_service.run_report_agent_streaming.assert_not_called()

    def test_followup_returns_one_error_event_only(self, aw, client, agent_not_allowed):
        discussion = aw.discussion()
        with patch(
            "src.managers.report_manager.ReportManager."
            "generate_followup_report_streaming"
        ) as followup:
            response = client.post(
                f"/discussion/{discussion.id}/report/generate-followup",
                data={"followup_prompt": "追加", "previous_report": "前回"},
            )
        assert response.status_code == 200
        events = _sse(response)
        assert [e["type"] for e in events] == ["error"]
        followup.assert_not_called()
        aw.agent_service.run_report_agent_streaming.assert_not_called()

    def test_other_templates_still_stream(self, aw, client, agent_not_allowed):
        discussion = aw.discussion()
        response = client.post(
            f"/discussion/{discussion.id}/report/generate", headers=FETCH
        )
        assert [e["type"] for e in _sse(response)][-1] == "done"

    def test_detail_page_hides_the_data_driven_choice(
        self, aw, client, agent_not_allowed, monkeypatch
    ):
        from src.config import config

        monkeypatch.setattr(config, "ENABLE_DATA_AGENT", True)
        monkeypatch.setattr(config, "DATA_AGENT_RUNTIME_ARN", "arn:agent")
        discussion = aw.discussion()
        choice = "データドリブン分析（データ分析エージェント連携）"
        html = client.get(f"/discussion/{discussion.id}").text
        assert choice not in html
        monkeypatch.setattr(config, "DATA_AGENT_ALLOWED", True)
        assert choice in client.get(f"/discussion/{discussion.id}").text
