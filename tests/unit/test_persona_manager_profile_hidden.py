"""PersonaManager: a hidden profile is redacted for readers who cannot manage it.

Owners and admins see everything; share recipients see only the name,
occupation, tags and avatar. AI use (``get_personas_for_use``) keeps the full
profile.
"""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from src.managers.components.analysis_record_archive import AnalysisRecordArchive
from src.managers.components.resource_sharing import ResourceSharing
from src.managers.components.source_file_catalog import SourceFileCatalog
from src.managers.persona_manager import PersonaManager
from src.models.persona import Persona
from tests.unit import test_persona_manager_sharing as sharing_world
from tests.unit.persona_u5_world import (
    ADMIN_P,
    SALES_PEER,
    A,
    World,
    make_persona,
)

pytestmark = pytest.mark.unit

SECRET = "口調は関西弁で語尾に「やで」"


def _hidden(world: World, **kwargs) -> Persona:
    persona = replace(
        make_persona(
            A.sub,
            ["sales"],
            background=SECRET,
            gender="female",
            city="大阪",
            **kwargs,
        ),
        profile_hidden=True,
    )
    return world.add_persona(persona)


@pytest.fixture
def world() -> World:
    return World()


class TestDetail:
    @pytest.mark.parametrize("who", [A, ADMIN_P])
    def test_people_who_manage_see_everything(self, world, who):
        persona = _hidden(world)
        detail = world.manager().get_persona_detail(who, persona.id)
        assert detail.persona.background == SECRET
        assert not detail.persona.profile_redacted

    def test_a_share_recipient_sees_the_redacted_copy(self, world):
        persona = _hidden(world)
        detail = world.manager().get_persona_detail(SALES_PEER, persona.id)
        assert detail.persona.profile_redacted
        assert detail.persona.background == ""
        assert detail.persona.gender is None
        assert detail.persona.name == persona.name
        assert detail.persona.tags == persona.tags

    def test_describe_redacts_too(self, world):
        persona = _hidden(world)
        detail = world.manager().describe_persona(SALES_PEER, persona)
        assert detail.persona.profile_redacted

    def test_a_shown_profile_is_unchanged(self, world):
        persona = world.add_persona(make_persona(A.sub, ["sales"], background=SECRET))
        detail = world.manager().get_persona_detail(SALES_PEER, persona.id)
        assert detail.persona.background == SECRET


class TestExport:
    def test_recipient_gets_only_the_shown_fields(self, world):
        persona = _hidden(world)
        body = world.manager().export_persona(SALES_PEER, persona.id).body
        assert "関西弁" not in body
        assert "大阪" not in body
        assert "効率" not in body
        # No empty sections and no "0 歳"
        assert "年齢" not in body
        assert "## 背景" not in body and "## 価値観" not in body
        assert persona.name in body and "会社員" in body and "都市" in body

    def test_owner_gets_everything(self, world):
        persona = _hidden(world)
        body = world.manager().export_persona(A, persona.id).body
        assert "関西弁" in body


class TestAnalysisRecord:
    def _advanced(self, world: World) -> Persona:
        return _hidden(
            world,
            generation_context={"mode": "advanced", "analysis_record_id": "rec"},
        )

    def test_recipient_gets_no_record(self, world):
        persona = self._advanced(world)
        archive = Mock(spec=AnalysisRecordArchive)
        found = world.manager(analysis_records=archive).get_analysis_record(
            SALES_PEER, persona.id
        )
        assert found is None
        archive.read_committed.assert_not_called()

    def test_owner_still_gets_it(self, world):
        persona = self._advanced(world)
        archive = Mock(spec=AnalysisRecordArchive)
        archive.read_committed.return_value = Mock()
        catalog = Mock(spec=SourceFileCatalog)
        catalog.availability.return_value = ()
        found = world.manager(
            analysis_records=archive, source_files=catalog
        ).get_analysis_record(A, persona.id)
        assert found is not None


class TestUse:
    def test_ai_use_gets_the_full_profile(self, world):
        persona = _hidden(world)
        world.persona_store.get_many.side_effect = lambda ids: {
            i: world.personas[i] for i in ids if i in world.personas
        }
        [used] = world.manager().get_personas_for_use(SALES_PEER, [persona.id])
        assert used.background == SECRET
        assert not used.profile_redacted

    def test_the_screen_gets_the_redacted_copy(self, world):
        persona = _hidden(world)
        world.persona_store.get_many.side_effect = lambda ids: {
            i: world.personas[i] for i in ids if i in world.personas
        }
        [shown] = world.manager().get_personas_shown_for_use(SALES_PEER, [persona.id])
        assert shown.profile_redacted
        assert shown.background == ""
        [owned] = world.manager().get_personas_shown_for_use(A, [persona.id])
        assert owned.background == SECRET


# --- lists and search (real ResourceSharing) ---------------------------------


@pytest.fixture
def lists():
    shared = sharing_world.World()
    owners = Mock()
    owners.labels.side_effect = lambda subs: {s: f"氏名-{s}" for s in subs}
    departments = Mock()
    departments.list_all.return_value = list(sharing_world.DEPARTMENTS)
    departments.get_many.side_effect = lambda ids: {
        d.group_id: d for d in sharing_world.DEPARTMENTS if d.group_id in ids
    }
    sharing = ResourceSharing(shared.store, departments, sleep=lambda _s: None)
    sharing.register(sharing_world.TABLE)
    bindings = Mock()
    bindings.list_for_persona.return_value = []
    manager = PersonaManager(
        persona_store=shared.persona_store,
        s3_service=Mock(),
        resource_sharing=sharing,
        owners=owners,
        binding_store=bindings,
        memory_service=None,
    )
    return shared, manager


def _hide(shared, pid: str) -> None:
    shared.personas[pid] = replace(shared.personas[pid], profile_hidden=True)


class TestLists:
    def test_shared_tab_redacts_hidden_rows(self, lists):
        shared, manager = lists
        shared.add("p1", "sub-b", {"sales"}, background=SECRET)
        _hide(shared, "p1")
        listing = manager.list_personas(sharing_world.MEMBER_A, "shared", None)
        [row] = listing.items
        assert row.profile_redacted and row.background == ""

    def test_owner_tab_keeps_everything(self, lists):
        shared, manager = lists
        shared.add("p1", "sub-b", {"sales"}, background=SECRET)
        _hide(shared, "p1")
        listing = manager.list_personas(sharing_world.MEMBER_B, "mine", None)
        assert listing.items[0].background == SECRET

    def test_search_does_not_match_a_hidden_background(self, lists):
        shared, manager = lists
        shared.add("p1", "sub-b", {"sales"}, background=SECRET)
        _hide(shared, "p1")
        result = manager.search_personas(sharing_world.MEMBER_A, "shared", "関西弁")
        assert result.items == []
        # The owner still finds it by the background
        mine = manager.search_personas(sharing_world.MEMBER_B, "mine", "関西弁")
        assert [p.id for p in mine.items] == ["p1"]

    def test_search_still_matches_the_name(self, lists):
        shared, manager = lists
        shared.add("p1", "sub-b", {"sales"}, name="山田", background=SECRET)
        _hide(shared, "p1")
        result = manager.search_personas(sharing_world.MEMBER_A, "shared", "山田")
        assert [p.id for p in result.items] == ["p1"]

    def test_json_list_redacts(self, lists):
        shared, manager = lists
        shared.add("p1", "sub-b", {"sales"}, background=SECRET)
        _hide(shared, "p1")
        [row] = manager.list_accessible_personas(sharing_world.MEMBER_A)
        assert row.background == ""


def test_redacted_copy_keeps_identity_fields():
    """Guard for the list template: the redacted copy is still a Persona."""
    persona = replace(make_persona("o"), profile_hidden=True).redacted()
    assert isinstance(persona, Persona) and persona.id
