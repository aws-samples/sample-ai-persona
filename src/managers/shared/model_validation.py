"""Shared utilities for model selection validation.

Used by AgentDiscussionManager and InterviewManager: check that the selected
model_id is available.
"""

from typing import Callable, Mapping, Optional, Type

from ...config import config
from ...models.errors import CodedError, ErrorCode
from ...models.model_registry import ModelSpec, models_in_scope, resolve_model_spec


def _is_accepted(model_id: str) -> bool:
    """A model of the current scope's list, or the environment's default model."""
    if model_id == config.AGENT_MODEL_ID:
        return True
    return any(
        spec.model_id == model_id for spec in models_in_scope(config.INFERENCE_SCOPE)
    )


def _called_spec(model_id: str) -> ModelSpec:
    """The spec of the model actually called (after reading it for the scope)."""
    return resolve_model_spec(model_id, config.INFERENCE_SCOPE, config.AGENT_MODEL_ID)


def validate_model_selection(
    model_ids: Optional[Mapping[str, Optional[str]]],
    error_cls: Type[CodedError],
    unsupported_code: ErrorCode,
    disabled_code: ErrorCode,
    unsupported_message: Callable[[str, str], str] = (
        lambda identifier,
        model_id: f"unsupported model_id {model_id!r} for {identifier!r}"
    ),
    disabled_message: Callable[[str], str] = (
        lambda model_id: f"model {model_id!r} needs the administrator's opt-in, "
        "which is off"
    ),
    *,
    gpt_allowed: Callable[[], bool],
) -> None:
    """Check that the selected model_ids are available.

    An unsupported model_id raises ``unsupported_code``; a model that needs the
    administrator's opt-in (the GPT models) while it is off raises ``disabled_code``.

    Args:
        model_ids: {identifier: model_id} map to check (None means the default model; skipped).
        error_cls: Exception class to raise (the caller's domain exception).
        unsupported_code: ErrorCode for an unsupported model_id.
        disabled_code: ErrorCode when the GPT models are not allowed.
        unsupported_message: (identifier, model_id) -> log message.
        disabled_message: model_id -> log message.
        gpt_allowed: Whether the administrator allows the GPT models. Called only
            when an opt-in model is chosen, so Claude-only selections never read
            the setting.
    """
    if not model_ids:
        return
    for identifier, model_id in model_ids.items():
        if model_id is None:
            continue
        if not _is_accepted(model_id):
            raise error_cls(
                unsupported_message(identifier, model_id),
                code=unsupported_code,
            )
    ensure_opt_in_allowed(
        model_ids,
        error_cls,
        disabled_code,
        disabled_message=disabled_message,
        gpt_allowed=gpt_allowed,
    )


def ensure_opt_in_allowed(
    model_ids: Optional[Mapping[str, Optional[str]]],
    error_cls: Type[CodedError],
    disabled_code: ErrorCode,
    disabled_message: Callable[[str], str] = (
        lambda model_id: f"model {model_id!r} needs the administrator's opt-in, "
        "which is off"
    ),
    *,
    gpt_allowed: Callable[[], bool],
) -> None:
    """Stop when a model that needs the administrator's opt-in is chosen while it is off.

    Unlike :func:`validate_model_selection` this does not refuse unknown IDs, so it
    can be run again on a stored selection (an unknown stored ID is called as the
    environment default).

    Args:
        model_ids: {identifier: model_id} map to check (None is skipped).
        error_cls: Exception class to raise (the caller's domain exception).
        disabled_code: ErrorCode when the GPT models are not allowed.
        disabled_message: model_id -> log message.
        gpt_allowed: Whether the administrator allows the GPT models. Called only
            when an opt-in model is chosen.
    """
    if not model_ids:
        return
    for model_id in model_ids.values():
        if not model_id:
            continue
        if _called_spec(model_id).requires_admin_opt_in and not gpt_allowed():
            raise error_cls(disabled_message(model_id), code=disabled_code)
