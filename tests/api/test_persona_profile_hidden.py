"""A hidden persona profile never reaches a share recipient's screens or API.

The profile carries one marker string in every hidden field; the detail page,
the export and the JSON API answered to a share recipient must not contain it,
while the owner and the admin still get it.
"""

from dataclasses import replace
from typing import Any, Iterator
from unittest.mock import patch

import pytest

from tests.api.test_persona_u5_router import U5, _as

pytestmark = pytest.mark.api

MARK = "ヒミツの口調"


@pytest.fixture
def hidden() -> Iterator[U5]:
    state = U5()
    persona = state.persona
    hidden = replace(
        persona.update(
            background=f"背景 {MARK}",
            values=[f"価値観 {MARK}"],
            pain_points=[f"課題 {MARK}"],
            goals=[f"目標 {MARK}"],
            city=f"都市{MARK}",
        ),
        profile_hidden=True,
    )
    hidden.generation_log = [{"type": "thinking", "content": f"ログ {MARK}"}]
    state.world.personas[persona.id] = hidden
    state.persona = hidden
    with (
        patch("web.routers.persona.get_persona_manager", return_value=state.manager),
        patch("web.routers.api.get_persona_manager", return_value=state.manager),
        patch(
            "web.routers.persona.get_persona_memory_manager",
            return_value=state.memory_manager,
        ),
    ):
        yield state


def _responses(client: Any, pid: str) -> dict[str, str]:
    return {
        path: client.get(path).text
        for path in (
            f"/persona/{pid}",
            f"/persona/{pid}/export",
            f"/api/personas/{pid}",
        )
    }


def test_share_recipient_gets_none_of_the_hidden_profile(client, hidden):
    pid = hidden.persona.id
    responses = _responses(_as(client, "peer"), pid)
    for path, body in responses.items():
        assert MARK not in body, path
        assert hidden.persona.name in body, path
    assert 'data-testid="persona-profile-hidden"' in responses[f"/persona/{pid}"]


@pytest.mark.parametrize("who", ["owner", "admin"])
def test_people_who_manage_get_everything(client, hidden, who):
    pid = hidden.persona.id
    responses = _responses(_as(client, who), pid)
    for path, body in responses.items():
        assert MARK in body, path
