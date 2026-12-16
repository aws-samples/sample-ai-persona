"""A hidden persona profile never reaches a share recipient's screens or API.

The profile carries one marker string in every hidden field. A share recipient
cannot open the detail page, the export or the JSON detail API (403, without
the marker), while the owner and the admin still get everything.
"""

from dataclasses import replace
from typing import Iterator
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


def test_share_recipient_cannot_open_the_detail_page_export_or_api(client, hidden):
    pid = hidden.persona.id
    peer = _as(client, "peer")
    for path in (
        f"/persona/{pid}",
        f"/persona/{pid}/header",
        f"/persona/{pid}/export",
        f"/api/personas/{pid}",
    ):
        response = peer.get(path)
        assert response.status_code == 403, path
        assert MARK not in response.text, path


@pytest.mark.parametrize("who", ["owner", "admin"])
def test_people_who_manage_get_everything(client, hidden, who):
    pid = hidden.persona.id
    caller = _as(client, who)
    for path in (f"/persona/{pid}", f"/persona/{pid}/export", f"/api/personas/{pid}"):
        response = caller.get(path)
        assert response.status_code == 200, path
        assert MARK in response.text, path
