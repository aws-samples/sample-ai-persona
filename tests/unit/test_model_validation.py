"""Unit tests for src.managers.shared.model_validation.

Tests the model selection validation logic shared by AgentDiscussionManager and
InterviewManager.
"""

import pytest

from src.models.errors import CodedError, ErrorCode
from src.managers.agent_discussion_manager import AgentDiscussionManagerError
from src.managers.interview_manager import InterviewValidationError
from src.managers.shared.model_validation import (
    ensure_opt_in_allowed,
    validate_model_selection,
)
from tests.error_helpers import raises_code


class _DummyError(CodedError):
    """Domain exception for tests."""


JP_HAIKU_5_5 = "jp.anthropic.claude-haiku-5-5"
JP_HAIKU_4_5 = "jp.anthropic.claude-haiku-4-5-20251001-v1:0"
GLOBAL_SONNET_5 = "global.anthropic.claude-sonnet-5"
TERRA = "global.openai.gpt-6.1-terra"
LUNA = "global.openai.gpt-6-luna"


def _validate_discussion(model_ids, gpt_allowed=lambda: False):
    validate_model_selection(
        model_ids,
        AgentDiscussionManagerError,
        ErrorCode.DISCUSSION_MODEL_UNSUPPORTED,
        ErrorCode.DISCUSSION_MODEL_ADDITIONAL_MODELS_DISABLED,
        gpt_allowed=gpt_allowed,
    )


def _validate_interview(model_ids, gpt_allowed=lambda: False):
    validate_model_selection(
        model_ids,
        InterviewValidationError,
        ErrorCode.INTERVIEW_MODEL_UNSUPPORTED,
        ErrorCode.INTERVIEW_MODEL_ADDITIONAL_MODELS_DISABLED,
        gpt_allowed=gpt_allowed,
    )


class TestValidateModelSelectionByScope:
    """Accepts only models in the scope list or the environment default."""

    @pytest.fixture
    def jp(self, monkeypatch):
        from src.config import config

        monkeypatch.setattr(config, "INFERENCE_SCOPE", "jp")
        monkeypatch.setattr(config, "AGENT_MODEL_ID", JP_HAIKU_5_5)

    @pytest.fixture
    def global_scope(self, monkeypatch):
        from src.config import config

        monkeypatch.setattr(config, "INFERENCE_SCOPE", "global")
        monkeypatch.setattr(
            config, "AGENT_MODEL_ID", "global.anthropic.claude-haiku-5-5"
        )

    def test_jp_accepts_the_jp_models(self, jp):
        _validate_discussion({"p1": JP_HAIKU_5_5, "p2": JP_HAIKU_4_5, "p3": None})
        _validate_interview({"p1": JP_HAIKU_4_5})

    def test_jp_accepts_the_agent_model_id_outside_the_list(self, jp, monkeypatch):
        from src.config import config

        monkeypatch.setattr(config, "AGENT_MODEL_ID", "custom.agent-model")
        _validate_discussion({"p1": "custom.agent-model"})

    def test_jp_rejects_a_global_model_for_discussion(self, jp):
        with raises_code(
            AgentDiscussionManagerError, ErrorCode.DISCUSSION_MODEL_UNSUPPORTED
        ):
            _validate_discussion({"p1": GLOBAL_SONNET_5})

    def test_jp_rejects_a_global_model_for_interview(self, jp):
        with raises_code(
            InterviewValidationError, ErrorCode.INTERVIEW_MODEL_UNSUPPORTED
        ):
            _validate_interview({"p1": GLOBAL_SONNET_5})

    def test_jp_rejects_a_gpt_model_as_unsupported(self, jp):
        with raises_code(
            AgentDiscussionManagerError, ErrorCode.DISCUSSION_MODEL_UNSUPPORTED
        ):
            _validate_discussion({"p1": TERRA}, gpt_allowed=lambda: True)

    def test_global_rejects_a_retired_model_as_unsupported(self, global_scope):
        with raises_code(
            AgentDiscussionManagerError, ErrorCode.DISCUSSION_MODEL_UNSUPPORTED
        ):
            _validate_discussion({"p1": "google.gemma-4-31b"}, gpt_allowed=lambda: True)

    def test_global_rejects_a_jp_model(self, global_scope):
        with raises_code(
            AgentDiscussionManagerError, ErrorCode.DISCUSSION_MODEL_UNSUPPORTED
        ):
            _validate_discussion({"p1": JP_HAIKU_4_5})

    def test_global_gpt_model_while_not_allowed_is_the_disabled_error(
        self, global_scope
    ):
        with raises_code(
            AgentDiscussionManagerError,
            ErrorCode.DISCUSSION_MODEL_ADDITIONAL_MODELS_DISABLED,
        ):
            _validate_discussion({"p1": TERRA})

    def test_interview_gpt_model_while_not_allowed_is_the_disabled_error(
        self, global_scope
    ):
        with raises_code(
            InterviewValidationError,
            ErrorCode.INTERVIEW_MODEL_ADDITIONAL_MODELS_DISABLED,
        ):
            _validate_interview({"p1": LUNA})

    def test_global_accepts_gpt_models_when_allowed(self, global_scope):
        _validate_discussion({"p1": TERRA, "p2": LUNA}, gpt_allowed=lambda: True)
        _validate_interview({"p1": LUNA}, gpt_allowed=lambda: True)

    def test_global_accepts_haiku_5_5(self, global_scope):
        _validate_discussion({"p1": "global.anthropic.claude-haiku-5-5"})

    def test_setting_is_read_only_when_a_gpt_model_is_chosen(self, global_scope):
        """Claude-only selections never read the administrator's setting."""
        calls = []

        def allowed():
            calls.append(1)
            return False

        _validate_discussion(
            {"p1": "global.anthropic.claude-haiku-5-5", "p2": None}, gpt_allowed=allowed
        )
        assert calls == []


class TestEnsureOptInAllowed:
    """The check run again on a stored selection (every interview send)."""

    @pytest.fixture(autouse=True)
    def global_scope(self, monkeypatch):
        from src.config import config

        monkeypatch.setattr(config, "INFERENCE_SCOPE", "global")
        monkeypatch.setattr(
            config, "AGENT_MODEL_ID", "global.anthropic.claude-haiku-5-5"
        )

    def _check(self, model_ids, allowed):
        ensure_opt_in_allowed(
            model_ids,
            InterviewValidationError,
            ErrorCode.INTERVIEW_MODEL_ADDITIONAL_MODELS_DISABLED,
            gpt_allowed=lambda: allowed,
        )

    def test_gpt_while_off_is_refused(self):
        with raises_code(
            InterviewValidationError,
            ErrorCode.INTERVIEW_MODEL_ADDITIONAL_MODELS_DISABLED,
        ):
            self._check({"p1": LUNA}, allowed=False)

    def test_gpt_while_on_passes(self):
        self._check({"p1": TERRA}, allowed=True)

    def test_unknown_stored_id_is_not_refused(self):
        """A retired stored ID is called as the environment default, so it is let through."""
        self._check({"p1": "openai.gpt-5.6-terra", "p2": None}, allowed=False)

    def test_nothing_chosen_passes(self):
        self._check(None, allowed=False)
