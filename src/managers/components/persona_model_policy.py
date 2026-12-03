"""Whether the GPT models may be chosen for discussions and interviews, and its setting.

Two Managers (``AgentDiscussionManager``, ``InterviewManager``) and
``SettingsManager`` ask the same question, and Managers cannot import each
other, so the decision lives in this component
(``.claude/rules/architecture.md``, Component layer).

The GPT models are selectable only when both hold:

1. ``ENABLE_ADDITIONAL_PERSONA_MODELS`` is true. CDK sets it from the Stage:
   true for the public Stage with the global inference scope, false for the
   closed network Stage and the jp scope (GPT has no domestic inference profile).
2. The administrator turned them on. While nothing is set, or the setting
   cannot be read, they stay off (fail closed).

The setting is saved on the version read (optimistic lock) and read with a
strong read every time. The ``AppSettingsStore`` is given to the constructor;
this component never reads ``service_factory``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any, Mapping, Optional

from ...config import config
from ...models.authz import Principal
from ...models.errors import CodedError, ErrorCode
from ...services.stores.app_settings_store import (
    PERSONA_MODELS_SETTING_KEY,
    SettingsVersionConflict,
)

if TYPE_CHECKING:
    from ...services.stores.app_settings_store import AppSettingsStore

logger = logging.getLogger(__name__)

#: Version of the stored item.
SETTING_SCHEMA_VERSION = 1
#: ``PersonaModelSectionView.notice`` values.
NOTICE_SAVED = "saved"
NOTICE_CONFLICT = "conflict"

_ON_VALUES = (True, "true", "on", "1")


@dataclass(frozen=True)
class PersonaModelSetting:
    """The administrator's setting."""

    allow_gpt: bool = False
    version: int = 0
    updated_by: Optional[str] = None
    updated_at: Optional[str] = None

    @classmethod
    def from_item(cls, item: Optional[Mapping[str, Any]]) -> "PersonaModelSetting":
        """The stored item, or the defaults when there is none."""
        if not item:
            return cls()
        return cls(
            allow_gpt=item.get("allow_gpt") is True,
            version=int(item.get("version") or 0),
            updated_by=str(item["updated_by"]) if item.get("updated_by") else None,
            updated_at=str(item["updated_at"]) if item.get("updated_at") else None,
        )


@dataclass(frozen=True)
class PersonaModelSectionView:
    """What the settings screen section shows.

    Attributes:
        setting: The current values and version.
        updated_by_name: Display name of who saved last (filled by the Manager).
        notice: ``saved`` or ``conflict``.
    """

    setting: PersonaModelSetting
    updated_by_name: Optional[str] = None
    notice: Optional[str] = None

    def update(self, **changes: Any) -> "PersonaModelSectionView":
        return replace(self, **changes)


class PersonaModelPolicy:
    """The release decision of the GPT models and its setting."""

    def __init__(self, settings_store: "AppSettingsStore") -> None:
        """
        Args:
            settings_store: Reads and writes the administrator's setting.
        """
        self._settings = settings_store

    @staticmethod
    def feature_enabled() -> bool:
        """Whether this environment can offer the GPT models at all."""
        return bool(config.ENABLE_ADDITIONAL_PERSONA_MODELS)

    def gpt_allowed(self) -> bool:
        """Whether the GPT models may be chosen now (one strong read; fail closed)."""
        if not self.feature_enabled():
            return False
        try:
            setting = PersonaModelSetting.from_item(
                self._settings.get(PERSONA_MODELS_SETTING_KEY)
            )
        except CodedError as e:
            logger.warning("persona model setting unreadable (%s)", type(e).__name__)
            return False
        return setting.allow_gpt

    def section_view(self) -> PersonaModelSectionView:
        """The current values and version.

        Raises:
            AppSettingsStoreError: The setting could not be read.
        """
        return PersonaModelSectionView(
            setting=PersonaModelSetting.from_item(
                self._settings.get(PERSONA_MODELS_SETTING_KEY)
            )
        )

    def save_setting(
        self,
        principal: Principal,
        form: Mapping[str, Any],
        *,
        now: datetime,
        error_type: type[CodedError] = CodedError,
    ) -> PersonaModelSectionView:
        """Check and save the section on the version read.

        The caller checked ``settings:manage``.

        Args:
            principal: The administrator.
            form: ``allow_gpt`` and ``version`` as sent.
            now: The time written as ``updated_at``.
            error_type: The caller's Manager exception.

        Raises:
            CodedError: As ``error_type``: ``REQUEST_INVALID`` (a bad version) or
                ``SETTINGS_VERSION_CONFLICT`` with the latest section in
                ``context["section"]``.
            AppSettingsStoreError: DynamoDB failed.
        """
        version = self._checked_version(form, error_type)
        allow = form.get("allow_gpt") in _ON_VALUES
        item: dict[str, Any] = {
            "schema_version": SETTING_SCHEMA_VERSION,
            "allow_gpt": allow,
            "updated_by": principal.sub,
            "updated_at": now.isoformat(),
        }
        try:
            new_version = self._settings.put_if_version(
                PERSONA_MODELS_SETTING_KEY, item, version
            )
        except SettingsVersionConflict as e:
            latest = self.section_view().update(notice=NOTICE_CONFLICT)
            raise error_type(
                "the setting changed after it was read",
                code=ErrorCode.SETTINGS_VERSION_CONFLICT,
                context={"section": latest},
            ) from e
        saved = PersonaModelSetting(
            allow_gpt=allow,
            version=new_version,
            updated_by=principal.sub,
            updated_at=now.isoformat(),
        )
        return PersonaModelSectionView(setting=saved, notice=NOTICE_SAVED)

    @staticmethod
    def _checked_version(form: Mapping[str, Any], error_type: type[CodedError]) -> int:
        try:
            version = int(form.get("version"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            version = -1
        if version < 0:
            raise error_type(
                "persona model setting refused",
                code=ErrorCode.REQUEST_INVALID,
                context={"field": "version"},
            )
        return version
