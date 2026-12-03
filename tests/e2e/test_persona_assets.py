"""§2 ペルソナ管理: long-term memory, knowledge base / dataset binding and export (Markdown).

The knowledge base and dataset are the ones already registered in the environment
(§8.2 / §8.3); the tests skip when none is offered. Bindings made here are
removed again, so the registered assets are left as they were.
"""

import re
import time
from pathlib import Path

import pytest
from playwright.sync_api import Locator, Page, expect

#: Knowledge added by hand is extracted by AgentCore Memory ("反映まで数分かかります").
MEMORY_REFLECT_TIMEOUT_S = 8 * 60
MEMORY_POLL_INTERVAL_S = 20


def _open_section(page: Page, persona_id: str, title: str) -> Locator:
    """Open a collapsed section of the persona detail page and return it."""
    page.goto(f"/persona/{persona_id}")
    section = page.locator("div.bg-white.rounded-lg.shadow-md").filter(
        has=page.locator("h2", has_text=title)
    )
    if section.count() == 0:
        pytest.skip(
            f"「{title}」 is not shown (the feature is off in this environment)"
        )
    section.locator("button").first.click()
    return section


def _open_knowledge_tab(page: Page, persona_id: str) -> Locator:
    section = _open_section(page, persona_id, "長期記憶")
    # Opening loads the summary tab; switching before it answers lets the late
    # summary response replace the knowledge tab again
    expect(section.locator("#memory-list-container")).to_be_attached()
    section.locator('button:has-text("知識・事実")').click()
    container = page.locator("#memory-list-container")
    # The summary tab loads first; wait until the knowledge tab has replaced it
    expect(container.locator('button:has-text("知識・事実情報を追加")')).to_be_visible()
    return container


def test_knowledge_added_by_hand_is_listed_and_deleted(
    page: Page, generated_personas: list[dict[str, str]], run_tag: str
) -> None:
    persona_id = generated_personas[1]["id"]
    container = _open_knowledge_tab(page, persona_id)

    topic = f"{run_tag} 好きな食べ物"
    container.locator('button:has-text("知識・事実情報を追加")').click()
    form = container.locator(f'form[hx-post="/persona/{persona_id}/memories"]').first
    form.locator('input[name="topic_name"]').fill(topic)
    form.locator('textarea[name="topic_content"]').fill(
        "味噌ラーメンが大好きで、週に2回は食べている"
    )
    form.locator('button[type="submit"]').click()
    outcome = page.locator("#memory-success-message").or_(
        form.locator(".memory-form-error")
    )
    expect(outcome.first).not_to_be_empty()
    # With the feature off, the form answers in its own error area
    if "長期記憶機能が無効です" in form.locator(".memory-form-error").inner_text():
        pytest.skip("long-term memory is off (ENABLE_LONG_TERM_MEMORY)")
    expect(page.locator("#memory-success-message")).to_contain_text(topic)

    # The memory is extracted asynchronously; reopen the tab until it is listed
    item = page.locator("#memory-items-list > div").filter(has_text=run_tag)
    deadline = time.monotonic() + MEMORY_REFLECT_TIMEOUT_S
    while not item.count() and time.monotonic() < deadline:
        time.sleep(MEMORY_POLL_INTERVAL_S)
        _open_knowledge_tab(page, persona_id)
    expect(item.first).to_be_visible()

    item_id = item.first.get_attribute("id") or ""
    item.first.locator("button[hx-delete]").click()
    expect(page.locator(f"#{item_id}")).to_have_count(0)


def test_knowledge_file_is_previewed_as_markdown(
    page: Page,
    generated_personas: list[dict[str, str]],
    tmp_path: Path,
    run_tag: str,
) -> None:
    """The file tab converts a file into an editable topic; nothing is saved."""
    persona_id = generated_personas[1]["id"]
    container = _open_knowledge_tab(page, persona_id)
    source = tmp_path / "knowledge.md"
    source.write_text(f"# {run_tag}\n\n店舗では現物を確かめてから買う。\n", "utf-8")

    container.locator('button:has-text("知識・事実情報を追加")').click()
    container.locator('button:has-text("ファイルアップロード")').click()
    container.locator("#knowledge_file").set_input_files(source)
    container.locator(
        f'form[hx-post="/persona/{persona_id}/memories/upload-preview"]'
        ' button[type="submit"]'
    ).click()

    preview = container.locator("#file-upload-preview-area")
    expect(preview).to_contain_text("ファイルプレビュー: knowledge.md")
    expect(preview.locator('textarea[name="topic_content"]')).to_have_value(
        re.compile("現物を確かめてから買う")
    )


def test_knowledge_base_is_bound_and_unbound(
    page: Page, generated_personas: list[dict[str, str]]
) -> None:
    persona_id = generated_personas[1]["id"]
    section = _open_section(page, persona_id, "ナレッジベース連携")
    content = section.locator("#kb-binding-content")
    expect(content).not_to_contain_text("読み込み中", timeout=30_000)
    if content.get_by_text("紐付けられるナレッジベースがありません").count():
        pytest.skip("no knowledge base is registered (§8.3)")
    if content.get_by_test_id("kb-binding-row").count():
        pytest.skip("the persona is already bound to a knowledge base")

    open_button = content.locator(
        '[data-testid^="kb-binding-"][data-testid$="-open-button"]'
    )
    dialog_id = open_button.first.get_attribute("data-dialog-open") or ""
    open_button.first.click()
    page.get_by_test_id(f"{dialog_id}-submit").click()

    row = content.get_by_test_id("kb-binding-row")
    expect(row).to_contain_text("紐付け済み")
    page.reload()
    section = _open_section(page, persona_id, "ナレッジベース連携")
    row = section.get_by_test_id("kb-binding-row")
    expect(row).to_be_visible()

    row.locator('button:has-text("解除")').click()
    expect(section.get_by_test_id("kb-binding-row")).to_have_count(0)


def test_dataset_is_bound_for_all_rows_and_unbound(
    page: Page, generated_personas: list[dict[str, str]]
) -> None:
    persona_id = generated_personas[1]["id"]
    section = _open_section(page, persona_id, "データセット紐付け")
    content = section.locator("#dataset-binding-content")
    expect(content).not_to_contain_text("読み込み中", timeout=30_000)
    open_button = content.locator(
        '[data-testid^="dataset-binding-"][data-testid$="-open-button"]'
    )
    if not open_button.count():
        pytest.skip("no dataset is offered for binding (§8.2)")

    dialog_id = open_button.first.get_attribute("data-dialog-open") or ""
    open_button.first.click()
    dialog = page.locator(f"#{dialog_id}")
    dialog.locator(
        'label:has-text("キー列で絞り込む") input[type="checkbox"]'
    ).uncheck()
    page.get_by_test_id(f"{dialog_id}-submit").click()

    row = content.get_by_test_id("dataset-binding-row").filter(
        has_text="全行対象（キー指定なし）"
    )
    expect(row).to_have_count(1)
    row.locator('button:has-text("プレビュー")').click()
    expect(page.locator("dialog[open], [role=dialog]:visible").last).to_contain_text(
        "データプレビュー"
    )
    page.keyboard.press("Escape")

    row.locator('button:has-text("解除")').click()
    expect(
        content.get_by_test_id("dataset-binding-row").filter(
            has_text="全行対象（キー指定なし）"
        )
    ).to_have_count(0)


def test_persona_is_exported_as_markdown(
    page: Page, generated_personas: list[dict[str, str]]
) -> None:
    persona = generated_personas[1]
    page.goto(f"/persona/{persona['id']}")
    with page.expect_download() as download_info:
        page.locator(f'a[href="/persona/{persona["id"]}/export"]').click()
    download = download_info.value
    assert download.suggested_filename.endswith(".md")
    assert persona["name"] in download.path().read_text(encoding="utf-8")
