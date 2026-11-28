"""Unit tests for src.managers.shared.model_validation.

Tests the model selection validation logic shared by AgentDiscussionManager and
InterviewManager.
"""

import pytest
from unittest.mock import patch

from src.models.errors import CodedError, ErrorCode
from src.managers.agent_discussion_manager import AgentDiscussionManagerError
from src.managers.interview_manager import InterviewValidationError
from src.models.model_registry import InferenceScope, ModelProvider, ModelSpec
from src.managers.shared.model_validation import (
    resolve_effective_persona_models,
    validate_document_size_for_models,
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


class TestResolveEffectivePersonaModels:
    """Tests for filling in config.AGENT_MODEL_ID for personas with no selection.

    config.AGENT_MODEL_ID may be set to any model by the environment, so personas
    with no persona_models selection (treated as None) must also be validated as models
    that are actually called.
    """

    def test_unselected_persona_falls_back_to_agent_model_id(self):
        with patch("src.managers.shared.model_validation.config") as mock_config:
            mock_config.AGENT_MODEL_ID = LUNA
            resolved = resolve_effective_persona_models(["persona-1"], None)

        assert resolved == {"persona-1": LUNA}

    def test_selected_persona_keeps_explicit_choice(self):
        with patch("src.managers.shared.model_validation.config") as mock_config:
            mock_config.AGENT_MODEL_ID = LUNA
            resolved = resolve_effective_persona_models(
                ["persona-1"], {"persona-1": TERRA}
            )

        assert resolved == {"persona-1": TERRA}


_LIMITED = ModelSpec(
    model_id="limited.model",
    display_name="Limited",
    provider=ModelProvider.BEDROCK,
    max_request_bytes=int(3.5 * 1024 * 1024),
    scope=InferenceScope.GLOBAL,
    base_model="limited",
)


@pytest.fixture
def limited_model(monkeypatch):
    """No listed model has a request size limit, so a limited spec stands in for one."""
    import src.managers.shared.model_validation as module

    real = module.resolve_model_spec

    def resolve(model_id, scope, default):
        if model_id == _LIMITED.model_id:
            return _LIMITED
        return real(model_id, scope, default)

    monkeypatch.setattr(module, "resolve_model_spec", resolve)


class TestValidateDocumentSizeForModels:
    """Tests for the total document size check against a model's max_request_bytes."""

    def test_over_limit_raises_capacity_error(self, limited_model):
        with pytest.raises(_DummyError) as exc_info:
            validate_document_size_for_models(
                4 * 1024 * 1024,  # 4MB > 3.5MB limit
                {"persona-1": _LIMITED.model_id},
                _DummyError,
                ErrorCode.DISCUSSION_MODEL_INPUT_TOO_LARGE,
            )

        assert exc_info.value.code is ErrorCode.DISCUSSION_MODEL_INPUT_TOO_LARGE

    def test_under_limit_passes(self, limited_model):
        validate_document_size_for_models(
            1 * 1024 * 1024,  # 1MB < 3.5MB limit
            {"persona-1": _LIMITED.model_id},
            _DummyError,
            ErrorCode.DISCUSSION_MODEL_INPUT_TOO_LARGE,
        )  # verify no exception is raised

    def test_no_persona_models_skips_validation(self):
        validate_document_size_for_models(
            100 * 1024 * 1024,  # 100MB
            None,
            _DummyError,
            ErrorCode.DISCUSSION_MODEL_INPUT_TOO_LARGE,
        )

    @pytest.mark.parametrize(
        "model_id", ["global.anthropic.claude-haiku-4-5-20251001-v1:0", TERRA, LUNA]
    )
    def test_listed_models_have_no_limit(self, model_id):
        validate_document_size_for_models(
            100 * 1024 * 1024,  # 100MB
            {"persona-1": model_id},
            _DummyError,
            ErrorCode.DISCUSSION_MODEL_INPUT_TOO_LARGE,
        )
