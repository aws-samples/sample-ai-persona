"""The share dialog and saving the shares.

The entry points under ``/share/{resource_type}/...`` are the same for every
shareable type. This Manager turns their values into ``ResourceSharing`` calls:

- the dialog content (choices, the state of each department, the notes),
- the change built from the picker's values (the browser's values are
  never trusted),
- the result of a save, with failures counted without names when the user
  may not read the target.

The decisions themselves are ``ResourceSharing``'s (and ``AccessPolicy``'s).
"""

import logging
import re
from dataclasses import dataclass, replace
from typing import Any, Callable, Iterable, Sequence, TypeVar

from ..models.authz import AccessTarget, Principal, ResourceType
from ..models.errors import CodedError, ErrorCode
from ..models.sharing import BulkShareFailure, ShareDialogView, SharingTable
from ..services.service_factory import service_factory
from .components.access_policy import AccessPolicy
from .components.profile_visibility import persona_target
from .components.resource_sharing import (
    MAX_TARGETS,
    VANISHED_LABEL,
    ResourceSharing,
    ResourceSharingError,
)
from .components.sharing_runtime import build_sharing_parts, shared_parts

logger = logging.getLogger(__name__)

__all__ = [
    "VANISHED_LABEL",
    "ShareSaveResult",
    "SharingManager",
    "SharingManagerError",
]

#: IDs are UUIDs (or similar); anything else is treated as a missing target.
_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,100}$")

_T = TypeVar("_T")


class SharingManagerError(CodedError):
    """An unexpected failure while sharing (retrying can help)."""

    code = ErrorCode.SHARE_UPDATE_FAILED


@dataclass(frozen=True)
class ShareSaveResult:
    """The result of a save.

    Attributes:
        resource_type: Type of the targets.
        total: Distinct targets of the request.
        updated: Targets saved (including the ones that did not change).
        failed: Targets that could not be saved.
    """

    resource_type: ResourceType
    total: int
    updated: tuple[str, ...]
    failed: tuple[BulkShareFailure, ...] = ()

    @property
    def is_complete(self) -> bool:
        """Whether every target was saved."""
        return not self.failed

    @property
    def named_failures(self) -> tuple[BulkShareFailure, ...]:
        """Failures whose target the user may read (shown with the name)."""
        return tuple(f for f in self.failed if f.display_name)

    @property
    def unnamed_failure_count(self) -> int:
        """Failures shown only as a count."""
        return sum(1 for f in self.failed if not f.display_name)

    @property
    def failed_ids(self) -> tuple[str, ...]:
        """IDs to select again when the list is reloaded."""
        return tuple(f.resource_id for f in self.failed)


class SharingManager:
    """The share dialog and the share saves for every registered type."""

    def __init__(
        self,
        resource_sharing: ResourceSharing | None = None,
        persona_store: Any = None,
    ) -> None:
        """Create the manager.

        Args:
            resource_sharing: The sharing component. The per-task instance
                shared with the other Managers when omitted.
            persona_store: Persona bodies, for the "hide profile details"
                setting (the singleton on first use when omitted).
        """
        self._persona_store = persona_store
        if resource_sharing is None:
            resource_sharing = shared_parts(
                lambda: build_sharing_parts(
                    service_factory.get_resource_share_store(),
                    service_factory.get_department_source(),
                    service_factory.get_user_source(),
                )
            ).sharing
        self._resource_sharing = resource_sharing

    # --- the type -------------------------------------------------------------------

    def resource_type_of(self, value: str) -> ResourceType:
        """The registered type named ``value``.

        Raises:
            CodedError: ``HTTP_ERROR`` (404) for unknown or unregistered types.
        """
        for table in self._resource_sharing.tables():
            if table.resource_type.value == value:
                return table.resource_type
        raise CodedError("resource type is not shareable", code=ErrorCode.HTTP_ERROR)

    def _table(self, value: str) -> SharingTable:
        resource_type = self.resource_type_of(value)
        return next(
            t
            for t in self._resource_sharing.tables()
            if t.resource_type is resource_type
        )

    # --- the dialog -----------------------------------------------------------------

    def dialog(
        self, principal: Principal, resource_type: str, resource_id: str
    ) -> ShareDialogView:
        """The dialog for one target. 404 when unreadable, 403 when
        readable only.
        """
        table = self._table(resource_type)
        self._require_valid_id(table, resource_id)
        view = self._guard(
            lambda: self._resource_sharing.dialog_state(
                principal, table.resource_type, [resource_id], bulk=False
            )
        )
        if table.resource_type is not ResourceType.PERSONA:
            return view
        persona = self._guard(lambda: self._personas.get(resource_id, consistent=True))
        if persona is None:
            raise CodedError("persona vanished", code=table.not_found)
        return replace(view, profile_hidden=persona.profile_hidden)

    def bulk_dialog(
        self, principal: Principal, resource_type: str, resource_ids: Sequence[str]
    ) -> ShareDialogView:
        """The dialog for a selection.

        Targets that cannot be managed, and malformed IDs, are only counted.
        """
        table = self._table(resource_type)
        ids = self._checked_ids(resource_ids)
        valid = [i for i in ids if _ID_PATTERN.match(i)]
        if not valid:
            raise CodedError("no readable target", code=table.not_found)
        view = self._guard(
            lambda: self._resource_sharing.dialog_state(
                principal, table.resource_type, valid, bulk=True
            )
        )
        invalid = len(ids) - len(valid)
        return replace(view, unmanageable_count=view.unmanageable_count + invalid)

    # --- saving ---------------------------------------------------------------------

    def save(
        self,
        principal: Principal,
        resource_type: str,
        resource_id: str,
        *,
        selected: Iterable[str],
        unchanged: Iterable[str],
        initial: Iterable[str],
        profile_hidden: bool | None = None,
    ) -> ShareSaveResult:
        """Save the shares of one target.

        Args:
            profile_hidden: For a persona, the "hide profile details"
                setting; ``None`` leaves it as it is, and so does a save that
                chooses no department. Hiding is written before the
                shares and showing after them, so neither a moment of the
                save nor a failed save shows details the owner chose to hide.

        Raises:
            CodedError: The type's NOT_FOUND, sharing validation / capacity
                codes, ``LOOKUP_UNAVAILABLE`` or ``SHARE_UPDATE_FAILED``.
            AccessDeniedError: Readable but not manageable.
        """
        table = self._table(resource_type)
        self._require_valid_id(table, resource_id)
        chosen = list(selected)

        def run() -> ShareSaveResult:
            change = self._resource_sharing.build_change(
                principal, selected=chosen, unchanged=unchanged, initial=initial
            )
            # The setting only means something toward the departments chosen here, so a
            # save that chooses none leaves it as it is (the dialog disables it too)
            applies = (
                profile_hidden is not None
                and chosen
                and table.resource_type is ResourceType.PERSONA
            )
            # Hiding goes first and showing goes last, so a failure on either side
            # leaves the profile hidden rather than shown
            if applies and profile_hidden:
                self._set_profile_hidden(principal, table, resource_id, True)
            self._resource_sharing.update_shares(
                principal, AccessTarget(table.resource_type, resource_id), change
            )
            if applies and profile_hidden is False:
                self._set_profile_hidden(principal, table, resource_id, False)
            return ShareSaveResult(table.resource_type, 1, (resource_id,))

        return self._guard(run)

    def bulk_save(
        self,
        principal: Principal,
        resource_type: str,
        resource_ids: Sequence[str],
        *,
        selected: Iterable[str],
        unchanged: Iterable[str],
        initial: Iterable[str],
    ) -> ShareSaveResult:
        """Save the shares of a selection.

        The counts and the scope are checked once; then each target is saved
        and the failures are reported (malformed IDs fail as missing).
        """
        table = self._table(resource_type)
        ids = self._checked_ids(resource_ids)
        valid = [i for i in ids if _ID_PATTERN.match(i)]

        def run() -> ShareSaveResult:
            change = self._resource_sharing.build_change(
                principal, selected=selected, unchanged=unchanged, initial=initial
            )
            updated: list[str] = []
            failures: dict[str, BulkShareFailure] = {}
            if valid:
                result = self._resource_sharing.bulk_update_shares(
                    principal,
                    [AccessTarget(table.resource_type, i) for i in valid],
                    change,
                )
                updated = list(result.updated)
                failures = {f.resource_id: f for f in result.failed}
            for resource_id in ids:
                if not _ID_PATTERN.match(resource_id):
                    failures[resource_id] = BulkShareFailure(
                        resource_id, table.not_found
                    )
            ordered = tuple(failures[i] for i in ids if i in failures)
            return ShareSaveResult(
                table.resource_type, len(ids), tuple(updated), ordered
            )

        return self._guard(run)

    # --- helpers --------------------------------------------------------------------

    @property
    def _personas(self) -> Any:
        if self._persona_store is None:
            self._persona_store = service_factory.get_persona_store()
        return self._persona_store

    def _set_profile_hidden(
        self,
        principal: Principal,
        table: SharingTable,
        persona_id: str,
        hidden: bool,
    ) -> None:
        """Write the setting of a persona the user manages, when it changes.

        Raises:
            CodedError: ``PERSONA_NOT_FOUND`` when unreadable, missing or
                deleted before the write.
            AccessDeniedError: Readable but not manageable.
        """
        persona = self._personas.get(persona_id, consistent=True)
        target = (
            AccessTarget.missing(table.resource_type, persona_id)
            if persona is None
            else persona_target(persona)
        )
        AccessPolicy.ensure_manageable(principal, target, table.not_found)
        assert persona is not None
        if persona.profile_hidden == hidden:
            return
        if not self._personas.update_profile_hidden(persona_id, hidden):
            raise CodedError("persona vanished", code=table.not_found)

    @staticmethod
    def _require_valid_id(table: SharingTable, resource_id: str) -> None:
        if not _ID_PATTERN.match(resource_id or ""):
            raise CodedError("malformed resource id", code=table.not_found)

    @staticmethod
    def _checked_ids(resource_ids: Sequence[str]) -> list[str]:
        ids = list(dict.fromkeys(i.strip() for i in resource_ids if i and i.strip()))
        if not ids:
            raise ResourceSharingError("no target", code=ErrorCode.SHARE_NO_TARGET)
        if len(ids) > MAX_TARGETS:
            raise ResourceSharingError(
                f"{len(ids)} targets exceed {MAX_TARGETS}",
                code=ErrorCode.SHARE_TOO_MANY_TARGETS,
                context={"max_targets": MAX_TARGETS},
            )
        return ids

    @staticmethod
    def _guard(run: Callable[[], _T]) -> _T:
        """Coded errors pass through; anything else becomes a Manager error."""
        try:
            return run()
        except CodedError:
            raise
        except Exception as e:
            logger.error("Unexpected error while sharing", exc_info=True)
            raise SharingManagerError(f"sharing failed ({type(e).__name__})") from e
