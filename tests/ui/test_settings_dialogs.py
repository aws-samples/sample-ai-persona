"""Settings dialogs that close after a successful save (marker ``ui``).

htmx eval is off, so these dialogs close through ``close_on_success`` rather
than an ``hx-on`` handler. A failed save keeps the dialog and its input.
"""

from typing import Any, Generator
from unittest.mock import Mock, patch

import pytest

from src.models.sharing import ScopedAssets
from tests.ui.conftest import UiHarness, render_page

DATASET = {
    "id": "d1",
    "name": "売上データ",
    "description": "",
    "notes": "",
    "columns": [{"name": "a", "data_type": "string", "description": ""}],
    "row_count": 3,
    "created_at": "2026-10-15T09:30:00",
}


@pytest.fixture
def settings_screen(ui: UiHarness, screen_client: Any) -> Generator[UiHarness]:
    settings_manager = Mock()
    settings_manager.get_all_knowledge_bases.return_value = ScopedAssets([], {})
    settings_manager.get_data_agent_settings.return_value = {
        "data_agent_allowed": False,
        "data_agent_enabled": False,
    }
    settings_manager.is_advanced_generation_section_offered.return_value = False
    settings_manager.is_persona_models_section_offered.return_value = False
    dataset_manager = Mock()
    dataset_manager.get_datasets.return_value = ScopedAssets([], {})
    with (
        patch(
            "web.routers.settings.get_settings_manager", return_value=settings_manager
        ),
        patch("web.routers.settings.get_dataset_manager", return_value=dataset_manager),
    ):
        for url in (
            "/settings/advanced-generation",
            "/settings/persona-models",
            "/settings/data-agent/status",
        ):
            ui.respond(url, body="")
        ui.load_screen(screen_client, "/settings")
    ui.settle()
    yield ui


def _is_open(ui: UiHarness, dialog_id: str) -> bool:
    return bool(
        ui.page.evaluate(
            "(id) => { const d = document.getElementById(id); return !!d && !d.hidden; }",
            dialog_id,
        )
    )


def _wait_until_request_ends(ui: UiHarness) -> None:
    ui.page.wait_for_function("() => !document.querySelector('.htmx-request')")
    ui.settle()


def _open_kb_dialog(ui: UiHarness) -> Any:
    ui.page.click("[data-testid='kb-register-modal-open-button']")
    dialog = ui.page.locator("#kb-register-modal")
    assert _is_open(ui, "kb-register-modal")
    dialog.locator("input[name='knowledge_base_id']").fill("ABCDE12345")
    dialog.locator("input[name='name']").fill("社内ナレッジ")
    return dialog


class TestKnowledgeBaseRegistration:
    def test_closes_after_a_successful_save(self, settings_screen: UiHarness) -> None:
        ui = settings_screen
        ui.respond("/settings/knowledge-bases", body="<p>登録済み</p>")
        dialog = _open_kb_dialog(ui)

        dialog.locator("button[type='submit']").click()

        ui.page.wait_for_selector("#kb-list >> text=登録済み")
        ui.page.wait_for_selector("#kb-register-modal[hidden]", state="attached")

    def test_stays_open_when_the_save_fails(self, settings_screen: UiHarness) -> None:
        ui = settings_screen
        ui.respond("/settings/knowledge-bases", status=400, body="")
        dialog = _open_kb_dialog(ui)

        dialog.locator("button[type='submit']").click()

        _wait_until_request_ends(ui)
        assert ui.requests.count("/settings/knowledge-bases") == 1
        assert _is_open(ui, "kb-register-modal")
        assert dialog.locator("input[name='name']").input_value() == "社内ナレッジ"


class TestDatasetEdit:
    @pytest.fixture
    def edit_dialog(self, ui: UiHarness) -> UiHarness:
        list_html = render_page(
            "settings/partials/dataset_list.html",
            datasets=[DATASET],
            dataset_scopes={"d1": []},
        )
        ui.respond(
            "/settings/datasets/form?dataset_id=d1",
            body=render_page("settings/partials/dataset_form.html", dataset=DATASET),
        )
        ui.load_component("asset_scope.html", list_html=list_html)
        ui.page.get_by_role("button", name="編集").click()
        ui.page.wait_for_selector("#edit-dataset-modal:not([hidden])", state="attached")
        ui.settle()
        return ui

    def test_closes_after_a_successful_save(self, edit_dialog: UiHarness) -> None:
        ui = edit_dialog
        ui.respond("/settings/datasets/d1", body="<p>更新済み</p>")

        ui.page.locator("#edit-dataset-modal button[type='submit']").click()

        ui.page.wait_for_selector("#dataset-list >> text=更新済み")
        ui.page.wait_for_selector("#edit-dataset-modal", state="detached")

    def test_stays_open_when_the_save_fails(self, edit_dialog: UiHarness) -> None:
        ui = edit_dialog
        ui.respond("/settings/datasets/d1", status=400, body="")

        ui.page.locator("#edit-dataset-modal button[type='submit']").click()

        _wait_until_request_ends(ui)
        assert ui.requests.count("/settings/datasets/d1") == 1
        assert _is_open(ui, "edit-dataset-modal")


class TestDatasetSchemaPreview:
    """Edits in the schema preview reach the columns that the upload sends."""

    @pytest.fixture
    def preview(self, settings_screen: UiHarness) -> UiHarness:
        ui = settings_screen
        ui.respond(
            "/settings/datasets/analyze",
            body=render_page(
                "settings/partials/schema_preview.html",
                columns=[{"name": "age", "data_type": "string", "description": ""}],
                row_count=3,
            ),
        )
        ui.page.click("[data-dialog-open='upload-modal']")
        ui.page.set_input_files(
            "#csv-file-input",
            files=[{"name": "a.csv", "mimeType": "text/csv", "buffer": b"age\n1\n"}],
        )
        ui.page.wait_for_selector("#schema-preview select")
        ui.settle()
        return ui

    def _column(self, ui: UiHarness) -> Any:
        return ui.page.evaluate(
            "() => Alpine.$data(document.getElementById('upload-form')).columns[0]"
        )

    def test_type_change_updates_the_column(self, preview: UiHarness) -> None:
        preview.page.select_option("#schema-preview select", "integer")

        assert self._column(preview)["data_type"] == "integer"

    def test_description_change_updates_the_column(self, preview: UiHarness) -> None:
        field = preview.page.locator("#schema-preview input[type='text']")
        field.fill("年齢")
        field.dispatch_event("change")

        assert self._column(preview)["description"] == "年齢"
