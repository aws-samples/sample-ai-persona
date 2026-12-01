"""Report preview rendering of generated markdown (marker ``ui``).

The preview shows LLM output, which may carry prompt-injected HTML. htmx treats
``data-hx-*`` like ``hx-*``, so such HTML must never make htmx send requests or
run handlers. Only the save form beside the content is wired to htmx.
"""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.ui.conftest import UiHarness

DISCUSSION_ID = "d1"

# Raw HTML passes through marked; every htmx attribute form is tried.
INJECTED_MARKDOWN = """# 議論のまとめ

価格は 3,000 円以下が望ましい。

<img src="/broken.png" alt="" data-hx-on-error="window.__pwned = 'data-hx-on-error'">
<div data-hx-post="/forged-post" data-hx-trigger="load" data-hx-swap="none">a</div>
<div hx-get="/forged-get" hx-trigger="load">b</div>
<div data-hx-on::load="window.__pwned = 'data-hx-on::load'">c</div>
<div hx-on--load="window.__pwned = 'hx-on--load'">d</div>
<p data-note="kept">本文の data 属性</p>
"""


def _load(ui: UiHarness) -> None:
    ui.respond("/broken.png", status=404)
    discussion = SimpleNamespace(id=DISCUSSION_ID, reports=[])
    ui.load_component(
        "report_preview.html",
        discussion=discussion,
        manageable=True,
        enable_data_driven_report=False,
    )


def _build_preview(ui: UiHarness, content: str) -> None:
    ui.page.evaluate(
        """(content) => _buildPreview(
            document.getElementById('report-display'),
            content, 'summary', '', 'd1', [], '')""",
        content,
    )
    ui.settle()
    # Give load triggers and the broken image's error event time to fire
    ui.page.wait_for_timeout(300)


@pytest.fixture
def preview(ui: UiHarness) -> UiHarness:
    _load(ui)
    _build_preview(ui, INJECTED_MARKDOWN)
    return ui


class TestInjectedHtmxAttributes:
    def test_no_request_is_sent_from_the_content(self, preview: UiHarness) -> None:
        assert preview.unexpected_requests == []
        assert preview.requests == ["/broken.png"]

    def test_no_handler_runs_from_the_content(self, preview: UiHarness) -> None:
        assert preview.page.evaluate("window.__pwned") is None

    def test_htmx_attributes_are_removed(self, preview: UiHarness) -> None:
        names = preview.page.evaluate(
            """() => [...document.querySelectorAll('#report-rendered-content *')]
                .flatMap((el) => [...el.attributes].map((a) => a.name))"""
        )
        assert [n for n in names if n.startswith(("hx-", "data-hx-"))] == []

    def test_other_data_attributes_are_kept(self, preview: UiHarness) -> None:
        kept = preview.page.locator("#report-rendered-content [data-note='kept']")
        assert kept.count() == 1

    def test_content_container_is_ignored_by_htmx(self, preview: UiHarness) -> None:
        rendered = preview.page.locator("#report-rendered-content")
        assert rendered.get_attribute("hx-disable") == ""
        assert rendered.locator("h1").inner_text() == "議論のまとめ"


class TestSaveForm:
    def test_save_posts_the_report(self, preview: UiHarness) -> None:
        save_url = f"/discussion/{DISCUSSION_ID}/report/save"
        preview.respond(save_url, body="<p>保存しました</p>")

        preview.page.get_by_role("button", name="保存する").click()

        preview.page.locator("#reports-container").get_by_text(
            "保存しました"
        ).wait_for()
        assert save_url in preview.requests


class TestHtmxEval:
    def test_eval_is_disabled(self, ui: UiHarness) -> None:
        _load(ui)
        assert ui.page.evaluate("htmx.config.allowEval") is False

    def test_templates_do_not_rely_on_hx_on(self) -> None:
        # With eval off an hx-on handler never runs, so one in a template is a silent no-op
        templates = Path(__file__).parents[2] / "web" / "templates"
        hx_on = re.compile(r"""\b(?:data-)?hx-on[\w:.-]*\s*=""")
        offenders = [
            str(path.relative_to(templates))
            for path in templates.rglob("*.html")
            if hx_on.search(path.read_text(encoding="utf-8"))
        ]
        assert offenders == []
