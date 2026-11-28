"""PersonaModelPolicy: whether the GPT models may be chosen, and its setting.

The GPT models are selectable only when the environment can offer them
(``ENABLE_ADDITIONAL_PERSONA_MODELS``, decided by CDK) and the administrator
turned them on. While nothing is set, or the setting cannot be read, they are off.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from src.config import config
from src.managers.components.persona_model_policy import (
    NOTICE_CONFLICT,
    NOTICE_SAVED,
    PersonaModelPolicy,
    PersonaModelSetting,
)
from src.models.authz import Principal, Role
from src.models.errors import CodedError, ErrorCode
from src.services.stores.app_settings_store import (
    PERSONA_MODELS_SETTING_KEY,
    AppSettingsStore,
    AppSettingsStoreError,
    SettingsVersionConflict,
)
from tests.error_helpers import raises_code

pytestmark = pytest.mark.unit

ADMIN = Principal(sub="admin-1", roles=frozenset({Role.ADMIN}))
NOW = datetime(2026, 11, 28, 9, 0, tzinfo=timezone.utc)


class _CallerError(CodedError):
    """Stands for the calling Manager's exception type."""


@pytest.fixture(autouse=True)
def _offered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "ENABLE_ADDITIONAL_PERSONA_MODELS", True)


def _policy(setting: dict | None = None) -> tuple[PersonaModelPolicy, Mock]:
    store = Mock(spec=AppSettingsStore)
    store.get.return_value = setting
    return PersonaModelPolicy(store), store


class TestGptAllowed:
    def test_off_while_nothing_is_set(self) -> None:
        policy, store = _policy(None)

        assert policy.gpt_allowed() is False
        store.get.assert_called_with(PERSONA_MODELS_SETTING_KEY)

    def test_on_when_the_administrator_allowed_it(self) -> None:
        policy, _ = _policy({"allow_gpt": True, "version": 1})

        assert policy.gpt_allowed() is True

    def test_off_when_the_administrator_turned_it_off(self) -> None:
        policy, _ = _policy({"allow_gpt": False, "version": 2})

        assert policy.gpt_allowed() is False

    def test_only_a_real_true_counts(self) -> None:
        policy, _ = _policy({"allow_gpt": "true", "version": 1})

        assert policy.gpt_allowed() is False

    def test_off_when_the_setting_cannot_be_read(self) -> None:
        policy, store = _policy()
        store.get.side_effect = AppSettingsStoreError("get_item failed")

        assert policy.gpt_allowed() is False

    def test_off_where_the_environment_cannot_offer_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(config, "ENABLE_ADDITIONAL_PERSONA_MODELS", False)
        policy, store = _policy({"allow_gpt": True, "version": 1})

        assert policy.gpt_allowed() is False
        store.get.assert_not_called()


class TestFeatureEnabled:
    @pytest.mark.parametrize("value", [True, False])
    def test_follows_the_environment(
        self, monkeypatch: pytest.MonkeyPatch, value: bool
    ) -> None:
        monkeypatch.setattr(config, "ENABLE_ADDITIONAL_PERSONA_MODELS", value)

        assert PersonaModelPolicy.feature_enabled() is value


class TestSectionView:
    def test_defaults_while_nothing_is_set(self) -> None:
        policy, _ = _policy(None)

        view = policy.section_view()

        assert view.setting == PersonaModelSetting()
        assert view.setting.allow_gpt is False
        assert view.setting.version == 0

    def test_stored_values(self) -> None:
        policy, _ = _policy(
            {
                "allow_gpt": True,
                "version": 3,
                "updated_by": "admin-1",
                "updated_at": "2026-11-27T00:00:00+00:00",
            }
        )

        setting = policy.section_view().setting

        assert setting.allow_gpt is True
        assert setting.version == 3
        assert setting.updated_by == "admin-1"
        assert setting.updated_at == "2026-11-27T00:00:00+00:00"

    def test_unreadable_setting_raises(self) -> None:
        policy, store = _policy()
        store.get.side_effect = AppSettingsStoreError("get_item failed")

        with pytest.raises(AppSettingsStoreError):
            policy.section_view()


class TestSaveSetting:
    def test_saves_on_the_version_read(self) -> None:
        policy, store = _policy()
        store.put_if_version.return_value = 4

        view = policy.save_setting(
            ADMIN, {"allow_gpt": "true", "version": "3"}, now=NOW
        )

        store.put_if_version.assert_called_once_with(
            PERSONA_MODELS_SETTING_KEY,
            {
                "schema_version": 1,
                "allow_gpt": True,
                "updated_by": "admin-1",
                "updated_at": NOW.isoformat(),
            },
            3,
        )
        assert view.setting.allow_gpt is True
        assert view.setting.version == 4
        assert view.notice == NOTICE_SAVED

    @pytest.mark.parametrize("sent", ["", None, "false", "off"])
    def test_anything_but_on_saves_off(self, sent: object) -> None:
        policy, store = _policy()
        store.put_if_version.return_value = 1

        view = policy.save_setting(ADMIN, {"allow_gpt": sent, "version": "0"}, now=NOW)

        assert store.put_if_version.call_args.args[1]["allow_gpt"] is False
        assert view.setting.allow_gpt is False

    @pytest.mark.parametrize("version", ["", "abc", "-1", None])
    def test_bad_version_is_refused(self, version: object) -> None:
        policy, store = _policy()

        with raises_code(_CallerError, ErrorCode.REQUEST_INVALID):
            policy.save_setting(
                ADMIN,
                {"allow_gpt": "true", "version": version},
                now=NOW,
                error_type=_CallerError,
            )
        store.put_if_version.assert_not_called()

    def test_conflict_carries_the_latest_section(self) -> None:
        policy, store = _policy({"allow_gpt": False, "version": 5})
        store.put_if_version.side_effect = SettingsVersionConflict("lost")

        with raises_code(_CallerError, ErrorCode.SETTINGS_VERSION_CONFLICT) as info:
            policy.save_setting(
                ADMIN,
                {"allow_gpt": "true", "version": "4"},
                now=NOW,
                error_type=_CallerError,
            )

        latest = info.value.context["section"]
        assert latest.setting.version == 5
        assert latest.setting.allow_gpt is False
        assert latest.notice == NOTICE_CONFLICT

    def test_store_failure_propagates(self) -> None:
        policy, store = _policy()
        store.put_if_version.side_effect = AppSettingsStoreError("put_item failed")

        with pytest.raises(AppSettingsStoreError):
            policy.save_setting(ADMIN, {"allow_gpt": "true", "version": "0"}, now=NOW)
