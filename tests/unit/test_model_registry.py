"""Unit tests for model_registry.

Checks the table and list per inference scope, resolve_model_spec (which decides the
model to call, with remapping) and display_name_for (never raises).
"""

import pytest

from src.config import Config
from src.models.model_registry import (
    SCOPE_DEFAULTS,
    SUPPORTED_MODELS,
    InferenceScope,
    ModelProvider,
    default_selectable_model_id,
    display_name_for,
    list_selectable_models,
    models_in_scope,
    resolve_model_spec,
)

# Per-scope defaults. The same values are written in cdk/test/deployment-profile.test.ts;
# changing either one makes both tests fail.
GLOBAL_HAIKU_5_5 = "global.anthropic.claude-haiku-5-5"
GLOBAL_HAIKU_4_5 = "global.anthropic.claude-haiku-4-5-20251001-v1:0"
GLOBAL_SONNET_5 = "global.anthropic.claude-sonnet-5"
GLOBAL_SONNET_5_5 = "global.anthropic.claude-sonnet-5-5"
JP_HAIKU_5_5 = "jp.anthropic.claude-haiku-5-5"
JP_HAIKU_4_5 = "jp.anthropic.claude-haiku-4-5-20251001-v1:0"
TERRA = "global.openai.gpt-6.1-terra"
LUNA = "global.openai.gpt-6-luna"
OPT_IN_MODEL_IDS = {TERRA, LUNA}


class TestScopeDefaults:
    """The three default model IDs per scope (same values as ScopeDefaults in CDK)."""

    def test_global_defaults(self):
        defaults = SCOPE_DEFAULTS[InferenceScope.GLOBAL]
        assert defaults.bedrock_model_id == GLOBAL_SONNET_5_5
        assert defaults.agent_model_id == GLOBAL_HAIKU_5_5
        assert defaults.survey_model_id == GLOBAL_HAIKU_5_5

    def test_jp_defaults(self):
        defaults = SCOPE_DEFAULTS[InferenceScope.JP]
        assert defaults.bedrock_model_id == JP_HAIKU_5_5
        assert defaults.agent_model_id == JP_HAIKU_5_5
        assert defaults.survey_model_id == JP_HAIKU_5_5

    def test_only_two_scopes(self):
        assert set(SCOPE_DEFAULTS) == {InferenceScope.GLOBAL, InferenceScope.JP}
        assert [scope.value for scope in InferenceScope] == ["global", "jp"]

    def test_config_class_default_is_the_global_agent_model(self):
        """The class attribute default without an environment variable is the global entry of SCOPE_DEFAULTS."""
        defaults = SCOPE_DEFAULTS[InferenceScope.GLOBAL]
        assert Config.AGENT_MODEL_ID == defaults.agent_model_id
        assert Config.BEDROCK_MODEL_ID == defaults.bedrock_model_id
        assert Config.SURVEY_MODEL_ID == defaults.survey_model_id


class TestScopeTables:
    """A table with scope and baseModel."""

    def test_global_has_six_models(self):
        ids = [spec.model_id for spec in models_in_scope(InferenceScope.GLOBAL)]
        assert ids == [
            GLOBAL_HAIKU_5_5,
            GLOBAL_HAIKU_4_5,
            GLOBAL_SONNET_5_5,
            GLOBAL_SONNET_5,
            TERRA,
            LUNA,
        ]

    def test_jp_has_two_models_only_jp_prefixed_without_opt_in(self):
        specs = models_in_scope(InferenceScope.JP)
        assert [spec.model_id for spec in specs] == [JP_HAIKU_5_5, JP_HAIKU_4_5]
        assert all(spec.model_id.startswith("jp.") for spec in specs)
        assert not any(spec.requires_admin_opt_in for spec in specs)

    @pytest.mark.parametrize("scope", list(InferenceScope))
    def test_exactly_one_default_per_scope_matching_scope_defaults(self, scope):
        defaults = [spec for spec in models_in_scope(scope) if spec.is_default]
        assert len(defaults) == 1
        assert defaults[0].model_id == SCOPE_DEFAULTS[scope].agent_model_id

    def test_same_model_has_same_base_model_and_display_name(self):
        pairs = [(GLOBAL_HAIKU_5_5, JP_HAIKU_5_5), (GLOBAL_HAIKU_4_5, JP_HAIKU_4_5)]
        for global_id, jp_id in pairs:
            global_spec = SUPPORTED_MODELS[global_id]
            jp_spec = SUPPORTED_MODELS[jp_id]
            assert global_spec.base_model == jp_spec.base_model
            assert global_spec.display_name == jp_spec.display_name
        assert SUPPORTED_MODELS[GLOBAL_HAIKU_5_5].display_name == "Claude Haiku 5.5"

    def test_opt_in_ids_match_the_cdk_additional_model_ids(self):
        """The same two as the extra model IDs in CDK (deployment-profile.ts)."""
        opt_in = {
            spec.model_id
            for spec in SUPPORTED_MODELS.values()
            if spec.requires_admin_opt_in
        }
        assert opt_in == OPT_IN_MODEL_IDS

    def test_gpt_models_use_the_responses_api(self):
        """GPT goes through the Responses API (Converse rejects document blocks)."""
        for model_id in OPT_IN_MODEL_IDS:
            assert SUPPORTED_MODELS[model_id].provider == ModelProvider.OPENAI_RESPONSES

    def test_retired_models_are_gone(self):
        for retired in (
            "openai.gpt-5.6-terra",
            "openai.gpt-5.6-luna",
            "google.gemma-4-31b",
        ):
            assert retired not in SUPPORTED_MODELS

    def test_every_spec_belongs_to_its_scope_by_prefix(self):
        for spec in SUPPORTED_MODELS.values():
            assert spec.scope == (
                InferenceScope.JP
                if spec.model_id.startswith("jp.")
                else InferenceScope.GLOBAL
            )


class TestListSelectableModels:
    """Only models belonging to the scope. GPT models only when the administrator allows them."""

    def test_global_disabled_lists_haiku_5_5_first_without_gpt(self):
        ids = [
            spec.model_id
            for spec in list_selectable_models(False, InferenceScope.GLOBAL)
        ]
        assert ids == [
            GLOBAL_HAIKU_5_5,
            GLOBAL_HAIKU_4_5,
            GLOBAL_SONNET_5_5,
            GLOBAL_SONNET_5,
        ]

    def test_global_enabled_includes_gpt(self):
        ids = [spec.model_id for spec in list_selectable_models(True, "global")]
        assert ids == [
            GLOBAL_HAIKU_5_5,
            GLOBAL_HAIKU_4_5,
            GLOBAL_SONNET_5_5,
            GLOBAL_SONNET_5,
            TERRA,
            LUNA,
        ]

    @pytest.mark.parametrize("enabled", [True, False])
    def test_jp_lists_two_models(self, enabled):
        ids = [spec.model_id for spec in list_selectable_models(enabled, "jp")]
        assert ids == [JP_HAIKU_5_5, JP_HAIKU_4_5]

    def test_unknown_scope_raises(self):
        with pytest.raises(ValueError):
            list_selectable_models(False, "us")


class TestDefaultSelectableModelId:
    """The default selection on the settings screen."""

    def test_agent_model_in_list_is_selected(self):
        models = list_selectable_models(False, "global")
        assert default_selectable_model_id(models, GLOBAL_SONNET_5) == GLOBAL_SONNET_5

    def test_agent_model_not_in_list_falls_back_to_list_default(self):
        models = list_selectable_models(False, "jp")
        assert default_selectable_model_id(models, "custom.model") == JP_HAIKU_5_5

    def test_gpt_agent_model_hidden_from_list_falls_back(self):
        models = list_selectable_models(False, "global")
        assert default_selectable_model_id(models, TERRA) == GLOBAL_HAIKU_5_5


class TestResolveModelSpec:
    """A single function decides the spec of the model to call."""

    @pytest.mark.parametrize(
        ("stored", "expected"),
        [
            (GLOBAL_HAIKU_4_5, JP_HAIKU_4_5),  # remapped to the same model
            (
                GLOBAL_SONNET_5,
                JP_HAIKU_5_5,
            ),  # no equivalent in the domestic scope, so the default
            (TERRA, JP_HAIKU_5_5),  # GPT has no domestic profile, so the default
            ("openai.gpt-5.6-terra", JP_HAIKU_5_5),  # retired IDs get the default
            (
                "unknown.model-id",
                JP_HAIKU_5_5,
            ),  # an ID not in the table gets the default
        ],
    )
    def test_functional_spec_examples_in_jp(self, stored, expected):
        spec = resolve_model_spec(stored, "jp", JP_HAIKU_5_5)
        assert spec.model_id == expected

    @pytest.mark.parametrize(
        ("stored", "expected"),
        [
            (JP_HAIKU_4_5, GLOBAL_HAIKU_4_5),
            (JP_HAIKU_5_5, GLOBAL_HAIKU_5_5),
        ],
    )
    def test_back_to_global_reads_jp_ids_as_global(self, stored, expected):
        assert (
            resolve_model_spec(stored, "global", GLOBAL_HAIKU_5_5).model_id == expected
        )

    def test_in_scope_id_is_itself(self):
        spec = resolve_model_spec(TERRA, InferenceScope.GLOBAL, GLOBAL_HAIKU_5_5)
        assert spec.model_id == TERRA
        assert spec.provider == ModelProvider.OPENAI_RESPONSES

    @pytest.mark.parametrize("empty", [None, ""])
    def test_none_or_empty_is_the_default(self, empty):
        assert resolve_model_spec(empty, "jp", JP_HAIKU_5_5).model_id == JP_HAIKU_5_5

    def test_unknown_id_in_global_goes_to_agent_model_id(self):
        """Even for global, an ID not in the table goes to AGENT_MODEL_ID."""
        spec = resolve_model_spec("unknown.model-id", "global", GLOBAL_HAIKU_5_5)
        assert spec.model_id == GLOBAL_HAIKU_5_5

    def test_retired_gpt_id_in_global_goes_to_agent_model_id(self):
        spec = resolve_model_spec("openai.gpt-5.6-luna", "global", GLOBAL_HAIKU_5_5)
        assert spec.model_id == GLOBAL_HAIKU_5_5

    def test_unknown_id_follows_a_gpt_default_in_global(self):
        spec = resolve_model_spec("unknown.model-id", "global", LUNA)
        assert spec.model_id == LUNA
        assert spec.requires_admin_opt_in is True

    def test_default_from_another_scope_is_used_as_is(self):
        """Even if AGENT_MODEL_ID is an ID of another scope, it is called with that spec."""
        spec = resolve_model_spec(None, "jp", GLOBAL_SONNET_5)
        assert spec.model_id == GLOBAL_SONNET_5
        assert spec.scope == InferenceScope.GLOBAL

    def test_explicit_default_from_another_scope_is_not_read_through(self):
        spec = resolve_model_spec(GLOBAL_HAIKU_4_5, "jp", GLOBAL_HAIKU_4_5)
        assert spec.model_id == GLOBAL_HAIKU_4_5

    def test_unlisted_default_gets_a_plain_bedrock_spec(self):
        spec = resolve_model_spec("unknown.model-id", "jp", "custom.model-v1")
        assert spec.model_id == "custom.model-v1"
        assert spec.display_name == "custom.model-v1"
        assert spec.provider == ModelProvider.BEDROCK
        assert spec.requires_admin_opt_in is False
        assert spec.max_request_bytes is None
        assert spec.scope == InferenceScope.JP

    def test_unknown_scope_raises(self):
        with pytest.raises(ValueError):
            resolve_model_spec(None, "world", GLOBAL_HAIKU_5_5)


class TestDisplayNameFor:
    """The display name uses the stored ID (unchanged)."""

    def test_none_falls_back_to_default_display_name(self):
        assert display_name_for(None) == "Claude Haiku 5.5"

    def test_unknown_id_falls_back_to_raw_value(self):
        assert display_name_for("unknown.model-id") == "unknown.model-id"

    def test_jp_id_has_the_same_name_as_global(self):
        assert display_name_for(JP_HAIKU_4_5) == "Claude Haiku 4.5"
        assert display_name_for(GLOBAL_HAIKU_4_5) == "Claude Haiku 4.5"


class TestRequestSizeLimit:
    def test_no_model_has_a_request_byte_limit(self):
        for spec in SUPPORTED_MODELS.values():
            assert spec.max_request_bytes is None
