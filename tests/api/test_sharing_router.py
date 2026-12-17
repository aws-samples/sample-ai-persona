"""API tests for the sharing endpoints (/share/...).

Manager and Component are real, the Store is an in-memory fake, and the department
list is replaced. Users are created via the AUTH_MODE=local login (login_as).
"""

import json
from typing import Any
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from src.managers.components.resource_sharing import ResourceSharing
from src.managers.sharing_manager import SharingManager
from tests.unit.test_sharing_manager_profile_hidden import PersonaBodies
from src.models.errors import LookupUnavailableError
from tests.conftest import login_as
from tests.unit.test_resource_sharing import DEPARTMENTS, TABLE, FakeStore

A = "local:a@example.com"  # member (sales)
B = "local:b@example.com"  # member (sales, plan)


@pytest.fixture
def store() -> FakeStore:
    return FakeStore()


@pytest.fixture
def departments() -> Mock:
    directory = Mock()
    directory.list_all.return_value = list(DEPARTMENTS)
    directory.get_many.side_effect = lambda ids: {
        d.group_id: d for d in DEPARTMENTS if d.group_id in ids
    }
    return directory


@pytest.fixture(autouse=True)
def sharing_manager(store, departments):
    sharing = ResourceSharing(store, departments, sleep=lambda _s: None)
    sharing.register(TABLE)
    manager = SharingManager(
        resource_sharing=sharing, persona_store=PersonaBodies(store)
    )
    with patch("web.routers.sharing.get_sharing_manager", return_value=manager):
        yield manager


def _as(client: Any, email: str, groups: tuple[str, ...], roles=("member",)) -> Any:
    login_as(client, email=email, roles=roles, groups=groups)
    return client


@pytest.fixture
def member_a(client):
    return _as(client, "a@example.com", ("sales",))


@pytest.fixture
def member_b(client):
    return _as(client, "b@example.com", ("sales", "plan"))


def _triggers(response: Any) -> dict[str, Any]:
    return json.loads(response.headers["HX-Trigger"])


# =============================================================================
# Dialog content (GET)
# =============================================================================


class TestDialog:
    def test_single_dialog_has_the_picker_and_notes(self, member_b, store):
        store.add("p1", B, {"sales"})
        response = member_b.get("/share/persona/p1/dialog")

        assert response.status_code == 200
        html = response.text
        assert "data-department-picker" in html
        assert 'name="departments_initial" value="sales"' in html
        assert 'hx-post="/share/persona/p1"' in html
        # The persona warning and the member note are tied to the save button
        assert "share-persona-notice" in html and "share-scope-note" in html
        assert 'aria-describedby="share-persona-notice share-scope-note' in html
        assert "選べるのは所属グループだけです" in html
        assert "生成過程" in html

    def test_bulk_dialog_counts_without_names(self, member_b, store):
        store.add("p1", B, {"sales"})
        store.add("p2", B)
        store.add("p3", A)  # Not readable
        response = member_b.get("/share/persona/dialog?ids=p1&ids=p2,p3")

        assert response.status_code == 200
        html = response.text
        assert "2 件中 1 件で共有中" in html
        assert "1 件は共有先を変えられません" in html
        assert "名前-p3" not in html
        assert 'name="ids" value="p1"' in html and 'name="ids" value="p3"' not in html
        assert 'hx-post="/share/persona"' in html

    def test_member_without_department_cannot_save(self, client, store):
        _as(client, "c@example.com", ())
        store.add("p1", "local:c@example.com")
        html = client.get("/share/persona/p1/dialog").text
        assert "所属グループがないため共有できません" in html
        assert "data-share-save" in html and "disabled" in html

    def test_shared_only_target_is_forbidden(self, member_b, store):
        store.add("p1", A, {"sales"})
        assert member_b.get("/share/persona/p1/dialog").status_code == 403

    def test_unreadable_and_missing_get_the_same_answer(self, member_b, store):
        store.add("p1", A)
        unreadable = member_b.get("/share/persona/p1/dialog")
        missing = member_b.get("/share/persona/nope/dialog")
        assert unreadable.status_code == missing.status_code == 404
        assert unreadable.text == missing.text
        assert unreadable.headers["HX-Trigger"] == missing.headers["HX-Trigger"]

    @pytest.mark.parametrize(
        "path", ["/share/discussion/p1/dialog", "/share/nope/dialog?ids=p1"]
    )
    def test_unregistered_type_is_not_found(self, member_a, path):
        assert member_a.get(path).status_code == 404

    def test_department_list_unavailable_is_retryable(
        self, member_a, store, departments
    ):
        store.add("p1", A)
        departments.list_all.side_effect = LookupUnavailableError("down")
        response = member_a.get("/share/persona/p1/dialog")
        assert response.status_code == 503


# =============================================================================
# Save (POST)
# =============================================================================


class TestSave:
    def test_single_save_closes_and_reloads(self, member_a, store):
        store.add("p1", A)
        response = member_a.post("/share/persona/p1", data={"departments": "sales"})

        assert response.status_code == 200 and response.text == ""
        triggers = _triggers(response)
        assert triggers["dialogClose"] == {"id": "share-dialog"}
        # The list (management screen) and the detail header (detail screen);
        # whichever is not on the screen is skipped by app.js.
        assert triggers["listReload"] == {
            "targets": ["#persona-list", "#persona-detail-header"]
        }
        assert triggers["showToast"]["message"] == "共有先を更新しました"
        assert store.bodies["p1"]["shared_group_ids"] == {"sales"}

    def test_bulk_save_toast_has_the_count(self, member_a, store):
        store.add("p1", A)
        store.add("p2", A)
        response = member_a.post(
            "/share/persona", data={"ids": ["p1", "p2"], "departments": "sales"}
        )
        assert _triggers(response)["showToast"]["message"] == (
            "2 件の共有先を更新しました"
        )

    def test_partial_failure_is_shown_in_the_dialog(self, member_a, store):
        store.add("p1", A)
        store.add("p2", B, {"sales"})  # Only shared with them (the name is readable)
        store.add("p3", B)  # Not readable
        response = member_a.post(
            "/share/persona",
            data={"ids": ["p1", "p2", "p3"], "departments": "sales"},
        )

        assert response.status_code == 200
        html = response.text
        assert "3 件中 1 件を更新しました" in html
        assert "名前-p2" in html and "名前-p3" not in html
        assert "名前を表示できない対象 1 件" in html
        assert 'data-failed-ids="p2,p3"' in html
        assert "HX-Trigger" not in response.headers

    def test_out_of_scope_value_is_shown_in_the_dialog(self, member_a, store):
        store.add("p1", A)
        response = member_a.post("/share/persona/p1", data={"departments": "hr"})

        assert response.status_code == 400
        assert response.headers["X-Render-Response"] == "true"
        assert "選べないグループが含まれています" in response.text
        assert "write_shares" not in store.calls

    def test_retryable_failure_is_shown_in_the_dialog(
        self, member_a, store, departments
    ):
        store.add("p1", A)
        departments.list_all.side_effect = LookupUnavailableError("down")
        response = member_a.post("/share/persona/p1", data={"departments": "sales"})

        assert response.status_code == 503
        assert response.headers["X-Render-Response"] == "true"
        assert 'role="alert"' in response.text

    def test_forbidden_is_shown_and_the_list_is_reloaded_on_close(
        self, member_b, store
    ):
        store.add("p1", A, {"sales"})
        response = member_b.post("/share/persona/p1", data={"departments": "plan"})

        assert response.status_code == 403
        assert response.headers["X-Render-Response"] == "true"
        assert "この操作の権限がありません" in response.text
        assert _triggers(response)["shareReloadOnClose"] == {"target": "#persona-list"}

    def test_unreadable_and_missing_save_get_the_same_answer(self, member_b, store):
        store.add("p1", A)
        unreadable = member_b.post("/share/persona/p1", data={"departments": "sales"})
        missing = member_b.post("/share/persona/nope", data={"departments": "sales"})
        assert unreadable.status_code == missing.status_code == 404
        assert unreadable.text == missing.text
        assert unreadable.headers["HX-Trigger"] == missing.headers["HX-Trigger"]

    def test_bulk_limits_are_shown_in_the_dialog(self, member_a):
        response = member_a.post("/share/persona", data={"departments": "sales"})
        assert response.status_code == 400
        assert "1件以上選択してください" in response.text

    def test_unexpected_error_is_a_toast(self, member_a, sharing_manager):
        with patch.object(sharing_manager, "save", side_effect=RuntimeError("bug")):
            response = member_a.post("/share/persona/p1", data={"departments": "x"})
        assert response.status_code == 500
        assert "showToast" in _triggers(response)
        assert "bug" not in response.text

    def test_unregistered_type_save_is_not_found(self, member_a):
        response = member_a.post("/share/nope/p1", data={"departments": "sales"})
        assert response.status_code == 404


class TestEntryChecks:
    def test_post_without_the_custom_header_is_rejected(self, test_app, store):
        store.add("p1", A)
        with TestClient(test_app) as plain:
            login_as(plain, email="a@example.com", groups=("sales",))
            response = plain.post("/share/persona/p1", data={"departments": "sales"})
        assert response.status_code == 403
        assert "shared_group_ids" not in store.bodies["p1"]

    def test_signed_out_user_is_stopped_at_the_entrance(self, test_app):
        with TestClient(test_app, headers={"HX-Request": "true"}) as anonymous:
            response = anonymous.get("/share/persona/p1/dialog")
        assert response.status_code == 401


# =============================================================================
# Sharing of survey templates and results
# =============================================================================


@pytest.fixture
def u7(client, survey_world):
    """ME signed in, with the real survey sharing behind /share/... (moto)."""
    from contextlib import ExitStack

    from tests.api.u7_world import ME, ApiWorld

    ME.login(client)
    world = ApiWorld(survey_world)
    with ExitStack() as stack:
        world.patch_routers(stack)
        yield world


class TestSurveyAssetsAreSharable:
    @pytest.mark.parametrize(
        ("resource_type", "target"),
        [("survey_template", "#survey-template-list"), ("survey", "#survey-list")],
    )
    def test_owner_shares_and_the_list_is_reloaded(
        self, u7, client, resource_type, target
    ):
        item = u7.template() if resource_type == "survey_template" else u7.survey()

        dialog = client.get(f"/share/{resource_type}/{item.id}/dialog")
        assert dialog.status_code == 200
        response = client.post(
            f"/share/{resource_type}/{item.id}", data={"departments": "sales"}
        )

        assert response.status_code == 200
        assert target in _triggers(response)["listReload"]["targets"]

    def test_bulk_share_of_templates(self, u7, client):
        first, second = u7.template(name="1"), u7.template(name="2")
        response = client.post(
            "/share/survey_template",
            data={"ids": [first.id, second.id], "departments": "sales"},
        )
        assert response.status_code == 200

    def test_unrelated_survey_cannot_be_shared(self, u7, client):
        survey = u7.survey("c")
        response = client.post(
            f"/share/survey/{survey.id}", data={"departments": "sales"}
        )
        assert response.status_code == 404


# =============================================================================
# Hiding profile details (persona only)
# =============================================================================


def _profile_box_checked(html: str) -> bool:
    """Whether the profile-hidden checkbox tag carries ``checked``."""
    start = html.rindex("<input", 0, html.index('data-testid="share-profile-hidden"'))
    tag = html[start : html.index(">", start)]
    return " checked" in tag


class TestProfileHidden:
    @pytest.fixture
    def bodies(self, sharing_manager) -> PersonaBodies:
        return sharing_manager._persona_store

    def test_single_persona_dialog_offers_the_option(self, member_a, store, bodies):
        store.add("p1", A)
        html = member_a.get("/share/persona/p1/dialog").text
        assert 'name="profile_option"' in html
        assert 'data-testid="share-profile-hidden"' in html
        assert not _profile_box_checked(html)

        bodies.hidden["p1"] = True
        html = member_a.get("/share/persona/p1/dialog").text
        assert _profile_box_checked(html)

    def test_hidden_dialog_drops_the_analysis_notice(self, member_a, store, bodies):
        store.add("p1", A)
        shown = member_a.get("/share/persona/p1/dialog").text
        assert 'data-testid="share-notice-analysis"' in shown

        bodies.hidden["p1"] = True
        hidden = member_a.get("/share/persona/p1/dialog").text
        assert 'data-testid="share-notice-analysis"' not in hidden
        assert 'data-testid="share-notice-ai-reflects"' in hidden

    def test_bulk_dialog_has_no_option(self, member_a, store):
        store.add("p1", A)
        html = member_a.get("/share/persona/dialog?ids=p1").text
        assert 'name="profile_option"' not in html

    def test_checked_box_hides(self, member_a, store, bodies):
        store.add("p1", A)
        response = member_a.post(
            "/share/persona/p1",
            data={"departments": "sales", "profile_option": "1", "profile_hidden": "1"},
        )
        assert response.status_code == 200
        assert bodies.hidden["p1"] is True

    def test_unchecked_box_shows(self, member_a, store, bodies):
        store.add("p1", A)
        bodies.hidden["p1"] = True
        member_a.post(
            "/share/persona/p1", data={"departments": "sales", "profile_option": "1"}
        )
        assert bodies.hidden["p1"] is False

    def test_a_form_without_the_option_changes_nothing(self, member_a, store, bodies):
        store.add("p1", A)
        bodies.hidden["p1"] = True
        member_a.post("/share/persona/p1", data={"departments": "sales"})
        assert bodies.hidden["p1"] is True
        assert bodies.calls == []
