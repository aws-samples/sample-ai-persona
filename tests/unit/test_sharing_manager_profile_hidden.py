"""SharingManager: the "hide profile details" option of the persona share dialog."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from src.managers.components.resource_sharing import ResourceSharing
from src.managers.sharing_manager import SharingManager
from src.models.errors import AccessDeniedError, CodedError, ErrorCode
from src.models.persona import Persona
from src.services.stores.resource_share_store import ResourceShareStoreError
from tests.error_helpers import raises_code
from tests.unit.test_resource_sharing import (
    ADMIN,
    DEPARTMENTS,
    MEMBER_A,
    MEMBER_B,
    TABLE,
    FakeStore,
)

pytestmark = pytest.mark.unit


class PersonaBodies:
    """PersonaStore stand-in that reads owner and shares from the FakeStore."""

    def __init__(self, store: FakeStore) -> None:
        self.store = store
        self.hidden: dict[str, bool] = {}
        self.calls: list[str] = []

    def get(self, persona_id: str, *, consistent: bool = False) -> Persona | None:
        body = self.store.bodies.get(persona_id)
        if body is None:
            return None
        persona = Persona.create_new(
            name="山田",
            age=40,
            occupation="店長",
            background="b",
            values=[],
            pain_points=[],
            goals=[],
        )
        return replace(
            persona,
            id=persona_id,
            owner_sub=body.get("owner_sub"),
            shared_group_ids=frozenset(body.get("shared_group_ids", ())),
            profile_hidden=self.hidden.get(persona_id, False),
        )

    def update_profile_hidden(self, persona_id: str, hidden: bool) -> bool:
        self.calls.append("profile")
        if persona_id not in self.store.bodies:
            return False
        self.hidden[persona_id] = hidden
        return True


@pytest.fixture
def store() -> FakeStore:
    return FakeStore()


@pytest.fixture
def bodies(store) -> PersonaBodies:
    return PersonaBodies(store)


@pytest.fixture
def manager(store, bodies) -> SharingManager:
    departments = Mock()
    departments.list_all.return_value = list(DEPARTMENTS)
    departments.get_many.side_effect = lambda ids: {
        d.group_id: d for d in DEPARTMENTS if d.group_id in ids
    }
    sharing = ResourceSharing(store, departments, sleep=lambda _s: None)
    sharing.register(TABLE)
    return SharingManager(resource_sharing=sharing, persona_store=bodies)


def _save(manager, principal, pid, *, hidden):
    return manager.save(
        principal,
        "persona",
        pid,
        selected=["sales"],
        unchanged=[],
        initial=[],
        profile_hidden=hidden,
    )


class TestDialog:
    def test_single_persona_dialog_carries_the_current_setting(
        self, manager, store, bodies
    ):
        store.add("p1", "sub-b", {"sales"})
        assert manager.dialog(MEMBER_B, "persona", "p1").profile_hidden is False

        bodies.hidden["p1"] = True
        assert manager.dialog(MEMBER_B, "persona", "p1").profile_hidden is True

    def test_bulk_dialog_has_no_option(self, manager, store):
        store.add("p1", "sub-b", {"sales"})
        view = manager.bulk_dialog(MEMBER_B, "persona", ["p1"])
        assert view.profile_hidden is None


class TestSave:
    def test_owner_turns_it_on_and_off(self, manager, store, bodies):
        store.add("p1", "sub-b")

        _save(manager, MEMBER_B, "p1", hidden=True)
        assert bodies.hidden["p1"] is True
        assert store.bodies["p1"]["shared_group_ids"] == {"sales"}

        _save(manager, MEMBER_B, "p1", hidden=False)
        assert bodies.hidden["p1"] is False

    def test_admin_may_change_it(self, manager, store, bodies):
        store.add("p1", "sub-b")
        _save(manager, ADMIN, "p1", hidden=True)
        assert bodies.hidden["p1"] is True

    @pytest.mark.parametrize("hidden", [True, False])
    def test_it_is_left_alone_when_no_department_is_chosen(
        self, manager, store, bodies, hidden
    ):
        store.add("p1", "sub-b", {"sales"})
        bodies.hidden["p1"] = not hidden
        manager.save(
            MEMBER_B,
            "persona",
            "p1",
            selected=[],
            unchanged=[],
            initial=["sales"],
            profile_hidden=hidden,
        )
        assert bodies.hidden["p1"] is (not hidden)
        assert "profile" not in bodies.calls
        assert not store.bodies["p1"].get("shared_group_ids")

    def test_hiding_is_written_before_the_shares(self, manager, store, bodies):
        store.add("p1", "sub-b")
        store.before_write.append(lambda: bodies.calls.append("shares"))
        _save(manager, MEMBER_B, "p1", hidden=True)
        assert bodies.calls == ["profile", "shares"]

    def test_showing_is_written_after_the_shares(self, manager, store, bodies):
        store.add("p1", "sub-b")
        bodies.hidden["p1"] = True
        store.before_write.append(lambda: bodies.calls.append("shares"))
        _save(manager, MEMBER_B, "p1", hidden=False)
        assert bodies.calls == ["shares", "profile"]

    def test_a_failed_save_keeps_the_profile_hidden(self, manager, store, bodies):
        store.add("p1", "sub-b")
        bodies.hidden["p1"] = True
        store.fail_writes += [ResourceShareStoreError("boom")] * 3
        with pytest.raises(CodedError):
            _save(manager, MEMBER_B, "p1", hidden=False)
        assert bodies.hidden["p1"] is True

    def test_omitted_leaves_it_unchanged(self, manager, store, bodies):
        store.add("p1", "sub-b")
        bodies.hidden["p1"] = True
        _save(manager, MEMBER_B, "p1", hidden=None)
        assert bodies.hidden["p1"] is True
        assert bodies.calls == []

    def test_unchanged_value_is_not_written(self, manager, store, bodies):
        store.add("p1", "sub-b")
        _save(manager, MEMBER_B, "p1", hidden=False)
        assert bodies.calls == []

    def test_share_recipient_is_forbidden_and_nothing_changes(
        self, manager, store, bodies
    ):
        store.add("p1", "sub-a", {"sales"})
        with pytest.raises(AccessDeniedError):
            _save(manager, MEMBER_B, "p1", hidden=True)
        assert "p1" not in bodies.hidden

    def test_unreadable_is_not_found(self, manager, store, bodies):
        store.add("p1", "sub-a")
        with raises_code(CodedError, ErrorCode.PERSONA_NOT_FOUND):
            _save(manager, MEMBER_B, "p1", hidden=True)
        assert "p1" not in bodies.hidden

    def test_deleted_meanwhile_is_not_found(self, manager, store, bodies):
        store.add("p1", "sub-a")
        original = bodies.update_profile_hidden

        def vanish(pid, hidden):
            del store.bodies[pid]
            return original(pid, hidden)

        bodies.update_profile_hidden = vanish
        with raises_code(CodedError, ErrorCode.PERSONA_NOT_FOUND):
            _save(manager, MEMBER_A, "p1", hidden=True)

    def test_omitting_the_argument_keeps_the_old_behaviour(
        self, manager, store, bodies
    ):
        store.add("p1", "sub-a")
        manager.save(
            MEMBER_A,
            "persona",
            "p1",
            selected=[],
            unchanged=[],
            initial=[],
        )
        assert bodies.calls == []
