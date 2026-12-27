"""Tests for hiding a persona's profile details from share recipients (model)."""

import pytest

from src.models.persona import Persona

pytestmark = pytest.mark.unit


def _persona(**kwargs) -> Persona:
    persona = Persona.create_new(
        name="山田 花子",
        age=42,
        occupation="店長",
        background="口調は関西弁で、語尾に「やで」を付ける",
        values=["誠実さ"],
        pain_points=["人手不足"],
        goals=["売上の回復"],
        gender="female",
        country="JP",
        city="大阪",
        tags=["小売", "管理職"],
    )
    persona.generation_log = [{"type": "thinking", "content": "考え中"}]
    persona.generation_context = {"mode": "advanced", "analysis_record_id": "r1"}
    persona.avatar_path = "s3://bucket/persona_avatars/p/a.webp"
    for key, value in kwargs.items():
        setattr(persona, key, value)
    return persona


class TestProfileHiddenFlag:
    def test_defaults_to_false(self):
        assert _persona().profile_hidden is False

    def test_false_is_not_stored(self):
        assert "profile_hidden" not in _persona().to_dict()

    def test_true_round_trips(self):
        data = _persona(profile_hidden=True).to_dict()
        assert data["profile_hidden"] is True
        assert Persona.from_dict(data).profile_hidden is True

    def test_missing_column_reads_as_false(self):
        data = _persona().to_dict()
        data.pop("profile_hidden", None)
        assert Persona.from_dict(data).profile_hidden is False

    def test_edit_keeps_the_flag(self):
        updated = _persona(profile_hidden=True).update(name="別名")
        assert updated.profile_hidden is True


class TestRedacted:
    def test_keeps_the_shown_fields(self):
        original = _persona(profile_hidden=True, owner_sub="owner")
        redacted = original.redacted()
        assert redacted.id == original.id
        assert redacted.name == "山田 花子"
        assert redacted.occupation == "店長"
        assert redacted.tags == ["小売", "管理職"]
        assert redacted.avatar_path == original.avatar_path
        assert redacted.owner_sub == "owner"
        assert redacted.profile_hidden is True

    def test_clears_the_hidden_fields(self):
        redacted = _persona(profile_hidden=True).redacted()
        assert redacted.profile_redacted is True
        assert redacted.age == 0
        assert redacted.background == ""
        assert redacted.values == []
        assert redacted.pain_points == []
        assert redacted.goals == []
        assert redacted.gender is None
        assert redacted.country is None
        assert redacted.city is None
        assert redacted.generation_log is None
        assert redacted.generation_context is None

    def test_does_not_change_the_original(self):
        original = _persona(profile_hidden=True)
        original.redacted()
        assert original.background.startswith("口調は関西弁")
        assert original.profile_redacted is False

    def test_redacted_marker_is_never_stored(self):
        data = _persona(profile_hidden=True).redacted().to_dict()
        assert "profile_redacted" not in data
        assert "関西弁" not in repr(data)
