"""Tests for ProfileVisibility (who sees a hidden persona profile)."""

from dataclasses import replace
import pytest

from src.managers.components.profile_visibility import (
    can_see_profile,
    shown_to,
)
from src.models.authz import Principal, Role
from src.models.persona import Persona

pytestmark = pytest.mark.unit

OWNER = "owner-sub"
GROUP = "g-sales"


def _principal(
    sub: str, *roles: Role, groups: frozenset[str] = frozenset()
) -> Principal:
    return Principal(sub=sub, roles=frozenset(roles), group_ids=groups)


def _persona(hidden: bool) -> Persona:
    persona = Persona.create_new(
        name="山田 花子",
        age=42,
        occupation="店長",
        background="口調は関西弁",
        values=["誠実さ"],
        pain_points=["人手不足"],
        goals=["売上の回復"],
    )
    persona = replace(persona.owned_by(OWNER), profile_hidden=hidden)
    persona.shared_group_ids = frozenset({GROUP})
    return persona


OWNER_P = _principal(OWNER, Role.MEMBER)
RECIPIENT = _principal("other", Role.MEMBER, groups=frozenset({GROUP}))
ADMIN = _principal("admin", Role.ADMIN)


class TestShownTo:
    @pytest.mark.parametrize("principal", [OWNER_P, RECIPIENT, ADMIN])
    def test_a_shown_profile_is_returned_as_is(self, principal):
        persona = _persona(hidden=False)
        assert shown_to(principal, persona) is persona
        assert can_see_profile(principal, persona)

    @pytest.mark.parametrize("principal", [OWNER_P, ADMIN])
    def test_people_who_manage_see_a_hidden_profile(self, principal):
        persona = _persona(hidden=True)
        assert shown_to(principal, persona) is persona
        assert can_see_profile(principal, persona)

    def test_a_share_recipient_gets_the_redacted_copy(self):
        persona = _persona(hidden=True)
        shown = shown_to(RECIPIENT, persona)
        assert not can_see_profile(RECIPIENT, persona)
        assert shown.profile_redacted
        assert shown.background == ""
        assert (shown.name, shown.occupation) == ("山田 花子", "店長")
