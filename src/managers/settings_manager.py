"""SettingsManager: manages system settings (knowledge base management, data agent
connection settings and connection test).

Rules:

- Every method of the settings screen first checks
  ``settings:manage``; others get ``SETTINGS_NOT_FOUND`` (the same 404 as a
  missing page) and nothing is read or changed. ``is_data_agent_available``
  only tells whether the agent is configured.
- The knowledge bases' usage scope changes with ``ADD`` / ``DELETE``;
  only added departments must exist. ``asset.scope_changed`` is logged.

Members see the knowledge bases they may use through ``PersonaManager``.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Mapping, Optional

from ..config import config
from ..models.authz import Permission, Principal, ResourceType
from ..models.errors import CodedError, ErrorCode
from ..models.knowledge_base import KB_TYPE_SELF_MANAGED, KB_TYPES, KnowledgeBase
from ..models.persona_binding import KB_TARGET_KEY
from ..models.sharing import AssetScopeChange, AssetScopeDialog, ScopedAssets
from ..services.stores.app_settings_store import AppSettingsStore, AppSettingsStoreError
from ..services.stores.knowledge_base_store import KnowledgeBaseStore
from ..services.stores.persona_binding_store import (
    PersonaBindingStore,
    PersonaBindingStoreError,
)
from ..services.service_factory import service_factory
from .components.access_policy import AccessPolicy
from .components.advanced_generation_policy import (
    AdvancedGenerationPolicy,
    SettingSectionView,
)
from .components.data_agent_policy import DataAgentPolicy
from .components.department_directory import DepartmentDirectory
from .components.persona_model_policy import (
    PersonaModelPolicy,
    PersonaModelSectionView,
)
from .components.owner_directory import OwnerDirectory
from .components.sharing_runtime import sharing_parts_from
from .shared.asset_scope import scope_dialog, scope_labels
from .shared.structured_log import log_event

logger = logging.getLogger(__name__)

_KB = ResourceType.KNOWLEDGE_BASE


class SettingsManagerError(CodedError):
    pass


def _int_or_none(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _missing_kb() -> SettingsManagerError:
    return SettingsManagerError(
        "no such knowledge base", code=ErrorCode.SETTINGS_NOT_FOUND
    )


class SettingsManager:
    def __init__(
        self,
        knowledge_base_store: Optional[KnowledgeBaseStore] = None,
        departments: Optional[DepartmentDirectory] = None,
        binding_store: Optional[PersonaBindingStore] = None,
        settings_store: Optional[AppSettingsStore] = None,
        owners: Optional[OwnerDirectory] = None,
        clock: Optional[Callable[[], datetime]] = None,
    ) -> None:
        """Create the manager.

        Args:
            knowledge_base_store: Knowledge base records (the singleton when omitted).
            departments: The per-task department copy (scope choices).
            binding_store: Persona bindings, removed with a deleted knowledge
                base (the singleton on first use when omitted).
            settings_store: The advanced generation and GPT model settings
                (the singleton on first use when omitted).
            owners: The owner-name copy, for "who saved last".
            clock: The time written as ``updated_at``.
        """
        self._kbs = knowledge_base_store or service_factory.get_knowledge_base_store()
        self._departments = departments
        self._binding_store = binding_store
        self._settings_store = settings_store
        self._owners = owners
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    @property
    def _bindings(self) -> PersonaBindingStore:
        if self._binding_store is None:
            self._binding_store = service_factory.get_persona_binding_store()
        return self._binding_store

    @property
    def _department_directory(self) -> DepartmentDirectory:
        if self._departments is None:
            self._departments = sharing_parts_from(service_factory).departments
        return self._departments

    @property
    def _generation_policy(self) -> AdvancedGenerationPolicy:
        if self._settings_store is None:
            self._settings_store = service_factory.get_app_settings_store()
        return AdvancedGenerationPolicy(self._settings_store)

    def _owner_label(self, sub: Optional[str]) -> Optional[str]:
        if not sub:
            return None
        if self._owners is None:
            self._owners = sharing_parts_from(service_factory).owners
        return self._owners.label(sub)

    # --- Advanced generation (beta) section ---

    @staticmethod
    def is_advanced_generation_section_offered() -> bool:
        """Whether the settings screen shows the advanced generation section.

        False where the feature is off (the closed network Stage).
        """
        return AdvancedGenerationPolicy.feature_enabled()

    @classmethod
    def _require_section_offered(cls) -> None:
        if not cls.is_advanced_generation_section_offered():
            raise SettingsManagerError(
                "advanced generation is off in this environment",
                code=ErrorCode.SETTINGS_NOT_FOUND,
            )

    def advanced_generation_section(self, principal: Principal) -> SettingSectionView:
        """The advanced generation section of the settings screen.

        Raises:
            CodedError: ``SETTINGS_NOT_FOUND`` without ``settings:manage``
                (nothing is read).
            SettingsManagerError: ``SETTINGS_NOT_FOUND`` where the feature is
                off (nothing is read), or the setting could not be read.
        """
        self._require_manage(principal)
        self._require_section_offered()
        try:
            view = self._generation_policy.section_view(
                self._department_directory.list_all()
            )
        except AppSettingsStoreError as e:
            raise SettingsManagerError("setting unreadable", code=e.code) from e
        return view.update(updated_by_name=self._owner_label(view.setting.updated_by))

    def save_advanced_generation_setting(
        self, principal: Principal, form: Mapping[str, Any]
    ) -> SettingSectionView:
        """Save the section on the version it was read at.

        Args:
            principal: The administrator.
            form: ``audience_mode``, ``department_groups``,
                ``allow_detailed_analysis`` and ``version`` as sent.

        Raises:
            AccessDeniedError: ``ACCESS_DENIED`` without ``settings:manage``
                (nothing is read or written).
            SettingsManagerError: ``SETTINGS_NOT_FOUND`` where the feature is
                off (nothing is read or written), ``REQUEST_INVALID``,
                ``SETTINGS_VERSION_CONFLICT`` (the latest section in
                ``context["section"]``) or a failed DynamoDB call.
        """
        AccessPolicy.require(principal, Permission.SETTINGS_MANAGE, resource_type=_KB)
        self._require_section_offered()
        try:
            view = self._generation_policy.save_setting(
                principal,
                form,
                self._department_directory.list_all(),
                now=self._clock(),
                error_type=SettingsManagerError,
            )
        except SettingsManagerError as e:
            if e.code is ErrorCode.SETTINGS_VERSION_CONFLICT:
                log_event(
                    "settings.advanced_generation_conflict",
                    actor_sub=principal.sub,
                    sent_version=_int_or_none(form.get("version")),
                )
            raise
        except AppSettingsStoreError as e:
            raise SettingsManagerError("setting not saved", code=e.code) from e
        setting = view.setting
        # Counts and modes only, never the department names
        log_event(
            "settings.advanced_generation_changed",
            actor_sub=principal.sub,
            version=setting.version,
            audience_mode=setting.audience_mode,
            department_count=len(setting.department_groups),
            allow_detailed_analysis=setting.allow_detailed_analysis,
        )
        return view.update(updated_by_name=self._owner_label(setting.updated_by))

    # --- Persona model (GPT) section ---

    @property
    def _model_policy(self) -> PersonaModelPolicy:
        if self._settings_store is None:
            self._settings_store = service_factory.get_app_settings_store()
        return PersonaModelPolicy(self._settings_store)

    @staticmethod
    def is_persona_models_section_offered() -> bool:
        """Whether the settings screen shows the GPT model section.

        False where GPT cannot be offered (the closed network Stage, the jp scope).
        """
        return PersonaModelPolicy.feature_enabled()

    @classmethod
    def _require_persona_models_offered(cls) -> None:
        if not cls.is_persona_models_section_offered():
            raise SettingsManagerError(
                "GPT models cannot be offered in this environment",
                code=ErrorCode.SETTINGS_NOT_FOUND,
            )

    def persona_models_section(self, principal: Principal) -> PersonaModelSectionView:
        """The GPT model section of the settings screen.

        Raises:
            CodedError: ``SETTINGS_NOT_FOUND`` without ``settings:manage``
                (nothing is read).
            SettingsManagerError: ``SETTINGS_NOT_FOUND`` where GPT cannot be
                offered (nothing is read), or the setting could not be read.
        """
        self._require_manage(principal)
        self._require_persona_models_offered()
        try:
            view = self._model_policy.section_view()
        except AppSettingsStoreError as e:
            raise SettingsManagerError("setting unreadable", code=e.code) from e
        return view.update(updated_by_name=self._owner_label(view.setting.updated_by))

    def save_persona_models_setting(
        self, principal: Principal, form: Mapping[str, Any]
    ) -> PersonaModelSectionView:
        """Save the GPT model section on the version it was read at.

        Args:
            principal: The administrator.
            form: ``allow_gpt`` and ``version`` as sent.

        Raises:
            AccessDeniedError: ``ACCESS_DENIED`` without ``settings:manage``
                (nothing is read or written).
            SettingsManagerError: ``SETTINGS_NOT_FOUND`` where GPT cannot be
                offered (nothing is read or written), ``REQUEST_INVALID``,
                ``SETTINGS_VERSION_CONFLICT`` (the latest section in
                ``context["section"]``) or a failed DynamoDB call.
        """
        AccessPolicy.require(principal, Permission.SETTINGS_MANAGE, resource_type=_KB)
        self._require_persona_models_offered()
        try:
            view = self._model_policy.save_setting(
                principal, form, now=self._clock(), error_type=SettingsManagerError
            )
        except SettingsManagerError as e:
            if e.code is ErrorCode.SETTINGS_VERSION_CONFLICT:
                log_event(
                    "settings.persona_models_conflict",
                    actor_sub=principal.sub,
                    sent_version=_int_or_none(form.get("version")),
                )
            raise
        except AppSettingsStoreError as e:
            raise SettingsManagerError("setting not saved", code=e.code) from e
        setting = view.setting
        log_event(
            "settings.persona_models_changed",
            actor_sub=principal.sub,
            version=setting.version,
            allow_gpt=setting.allow_gpt,
        )
        return view.update(updated_by_name=self._owner_label(setting.updated_by))

    @staticmethod
    def _require_manage(principal: Principal) -> None:
        AccessPolicy.require(
            principal,
            Permission.SETTINGS_MANAGE,
            hidden_as=ErrorCode.SETTINGS_NOT_FOUND,
            resource_type=_KB,
        )

    # --- Knowledge base management ---

    def get_all_knowledge_bases(
        self, principal: Principal
    ) -> ScopedAssets[KnowledgeBase]:
        """Registered KBs and their usage scope (admin only)."""
        self._require_manage(principal)
        kbs = self._kbs.list_all()
        departments = self._department_directory.list_all() if kbs else []
        return ScopedAssets(
            items=kbs,
            scope_labels={
                kb.id: scope_labels(sorted(kb.shared_group_ids), departments)
                for kb in kbs
            },
        )

    def create_knowledge_base(
        self,
        principal: Principal,
        knowledge_base_id: str,
        name: str,
        description: str = "",
        kb_type: str = KB_TYPE_SELF_MANAGED,
    ) -> KnowledgeBase:
        """Register a KB (the usage scope starts as admin only).

        Raises:
            SettingsManagerError: ``REQUEST_INVALID`` when ``kb_type`` is not
                one of ``KB_TYPES``.
        """
        self._require_manage(principal)
        if kb_type not in KB_TYPES:
            raise SettingsManagerError(
                "unknown knowledge base type", code=ErrorCode.REQUEST_INVALID
            )
        kb = KnowledgeBase.create_new(
            knowledge_base_id=knowledge_base_id.strip(),
            name=name.strip(),
            description=description.strip(),
            kb_type=kb_type,
        )
        self._kbs.put_new(kb)
        logger.info("Knowledge base registered: %s", kb.id)
        return kb

    def delete_knowledge_base(self, principal: Principal, kb_id: str) -> None:
        """Delete a knowledge base registration and its persona bindings.

        A failed binding delete is logged and the delete still succeeds: the
        bindings left behind have no target and are skipped when read.
        """
        self._require_manage(principal)
        self._kbs.delete(kb_id)
        logger.info("Knowledge base deleted: %s", kb_id)
        try:
            self._bindings.delete_for_target(kb_id, KB_TARGET_KEY)
        except PersonaBindingStoreError as e:
            logger.warning(
                "Failed to delete bindings of knowledge base %s: %s",
                kb_id,
                type(e).__name__,
            )

    def scope_dialog(self, principal: Principal, kb_id: str) -> AssetScopeDialog:
        """What the usage-scope dialog shows.

        Raises:
            CodedError: ``SETTINGS_NOT_FOUND`` (missing knowledge base).
        """
        self._require_manage(principal)
        kb = self._kbs.get(kb_id, consistent=True)
        if kb is None:
            raise _missing_kb()
        return scope_dialog(
            _KB,
            kb.id,
            kb.name,
            kb.shared_group_ids,
            self._department_directory.list_all(),
        )

    def update_scope(
        self, principal: Principal, kb_id: str, change: AssetScopeChange
    ) -> KnowledgeBase:
        """Change the usage scope with ``ADD`` / ``DELETE``.

        Raises:
            CodedError: ``SETTINGS_NOT_FOUND`` (missing knowledge base) or
                ``SHARE_SCOPE_INVALID`` (an added department does not exist).
        """
        self._require_manage(principal)
        existing = {d.group_id for d in self._department_directory.list_all()}
        if not change.add <= existing:
            raise SettingsManagerError(
                "a department that does not exist was sent",
                code=ErrorCode.SHARE_SCOPE_INVALID,
            )
        if not self._kbs.update_scope(kb_id, add=change.add, remove=change.remove):
            raise _missing_kb()
        log_event(
            "asset.scope_changed",
            resource_type=_KB.value,
            resource_id=kb_id,
            added=sorted(change.add),
            removed=sorted(change.remove),
            actor_sub=principal.sub,
        )
        kb = self._kbs.get(kb_id, consistent=True)
        if kb is None:
            raise _missing_kb()
        return kb

    # --- Data analysis agent settings ---

    def get_data_agent_settings(self, principal: Principal) -> Dict[str, Any]:
        """Connection settings of the data analysis agent (admin only).

        Closed network: when this environment may not use the agent,
        only ``data_agent_allowed=False`` and ``data_agent_enabled=False`` are
        returned (no ARN, no region), and the screen shows a notice instead of
        the form.
        """
        self._require_manage(principal)
        if not DataAgentPolicy.allowed():
            return {"data_agent_allowed": False, "data_agent_enabled": False}
        return {
            "data_agent_allowed": True,
            "data_agent_enabled": config.ENABLE_DATA_AGENT,
            "data_agent_runtime_arn": config.DATA_AGENT_RUNTIME_ARN,
            "data_agent_region": config.DATA_AGENT_REGION,
        }

    def save_data_agent_settings(
        self,
        principal: Principal,
        runtime_arn: Optional[str],
        region: str,
        enabled: bool,
    ) -> None:
        """Save the data analysis agent connection settings.

        Closed network: refused with ``DATA_AGENT_NOT_ALLOWED``
        before any value changes when the agent is not allowed here. Only the
        three connection values are ever written; ``DATA_AGENT_ALLOWED`` never is.
        """
        self._require_manage(principal)
        DataAgentPolicy.ensure_allowed(SettingsManagerError)
        config.DATA_AGENT_RUNTIME_ARN = runtime_arn
        config.DATA_AGENT_REGION = region
        config.ENABLE_DATA_AGENT = enabled
        logger.info(
            "データ分析エージェント設定更新: enabled=%s, region=%s", enabled, region
        )

    @staticmethod
    def is_data_agent_available() -> bool:
        """Whether the data analysis agent is available (including allowed)."""
        return DataAgentPolicy.available()

    @staticmethod
    def is_data_agent_allowed() -> bool:
        """Whether this environment may use the data agent (no permission needed)."""
        return DataAgentPolicy.allowed()

    def test_data_agent_connection(self, principal: Principal) -> str:
        """Run a connection test to the data analysis agent (no connection if it may not be used)."""
        self._require_manage(principal)
        DataAgentPolicy.ensure_allowed(SettingsManagerError)
        if not config.DATA_AGENT_RUNTIME_ARN:
            raise SettingsManagerError(
                "runtime ARN is not configured",
                code=ErrorCode.DATA_AGENT_NOT_CONFIGURED,
            )

        try:
            data_agent_service = service_factory.get_data_agent_service()
            if not data_agent_service:
                raise SettingsManagerError(
                    "data agent service could not be initialized",
                    code=ErrorCode.DATA_AGENT_CONNECTION_FAILED,
                )
            result = data_agent_service.query("利用可能なテーブル一覧を教えてください")
            return result.text
        except SettingsManagerError:
            raise
        except Exception as e:
            logger.error("データ分析エージェント接続テストエラー: %s", type(e).__name__)
            raise SettingsManagerError(
                f"data agent connection test failed ({type(e).__name__})",
                code=ErrorCode.DATA_AGENT_CONNECTION_FAILED,
            ) from e
