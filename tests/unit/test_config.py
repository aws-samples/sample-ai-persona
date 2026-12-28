"""
Unit tests for the Config class.

Covers settings management, environment variable loading, and default values.
"""

import os
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest  # noqa: F401 - used by test_invalid_value_raises


class TestConfigDefaults:
    """Tests for Config default values."""

    def test_default_dynamodb_settings(self):
        """Default DynamoDB settings."""
        from src.config import Config

        with patch.dict(os.environ, {}, clear=True):
            config = Config()
            assert config.DYNAMODB_TABLE_PREFIX == "AIPersona"
            assert config.DYNAMODB_REGION == "us-east-1"

    def test_default_file_settings(self):
        """Default file settings."""
        from src.config import Config

        config = Config()
        assert config.UPLOAD_DIR == "uploads/"
        assert config.MAX_FILE_SIZE == 10 * 1024 * 1024  # 10MB
        assert config.MAX_IMAGE_SIZE == 5 * 1024 * 1024  # 5MB
        assert config.MAX_REQUEST_PAYLOAD_SIZE == 32 * 1024 * 1024  # 32MB

    def test_size_limits_are_single_source_of_truth(self):
        """Size limits are referenced from config as the single source of truth.

        Verifies the 5MB image and 32MB total-request constants live in config
        instead of being hardcoded in each Manager (prevents duplicate definitions).
        """
        from src.config import config
        from src.managers.file_manager import FileManager

        assert FileManager.DISCUSSION_IMAGE_MAX_SIZE == config.MAX_IMAGE_SIZE
        assert FileManager.SURVEY_IMAGE_MAX_SIZE == config.MAX_IMAGE_SIZE
        assert (
            FileManager.DISCUSSION_DOCUMENT_TOTAL_MAX_SIZE
            == config.MAX_REQUEST_PAYLOAD_SIZE
        )

    def test_default_aws_settings(self):
        """Default AWS settings."""
        from src.config import Config

        with patch.dict(os.environ, {}, clear=True):
            config = Config()
            assert config.AWS_REGION == "us-east-1"
            assert (
                "claude" in config.BEDROCK_MODEL_ID.lower()
                or "anthropic" in config.BEDROCK_MODEL_ID.lower()
            )

    def test_default_ai_settings(self):
        """Default AI generation settings."""
        from src.config import Config

        config = Config()
        assert config.MAX_TOKENS == 4000


class TestConfigEnvironmentVariables:
    """Tests for loading settings from environment variables."""

    def test_aws_region_from_env(self):
        """AWS_REGION is read from the environment."""
        from src.config import Config

        with patch.dict(os.environ, {"AWS_REGION": "ap-northeast-1"}):
            config = Config()
            assert config.AWS_REGION == "ap-northeast-1"

    def test_bedrock_model_id_from_env(self):
        """BEDROCK_MODEL_ID is read from the environment."""
        from src.config import Config

        with patch.dict(os.environ, {"BEDROCK_MODEL_ID": "custom-model-id"}):
            config = Config()
            assert config.BEDROCK_MODEL_ID == "custom-model-id"

    def test_dynamodb_table_prefix_from_env(self):
        """DYNAMODB_TABLE_PREFIX is read from the environment."""
        from src.config import Config

        with patch.dict(os.environ, {"DYNAMODB_TABLE_PREFIX": "CustomPrefix"}):
            config = Config()
            assert config.DYNAMODB_TABLE_PREFIX == "CustomPrefix"

    def test_dynamodb_region_from_env(self):
        """DYNAMODB_REGION is read from the environment."""
        from src.config import Config

        with patch.dict(os.environ, {"DYNAMODB_REGION": "eu-west-1"}):
            config = Config()
            assert config.DYNAMODB_REGION == "eu-west-1"


class TestConfigProperties:
    """Tests for Config properties."""

    def test_upload_dir_property(self):
        """The upload_dir property returns a Path object."""
        from src.config import Config

        config = Config()
        assert isinstance(config.upload_dir, Path)
        # Compare after stripping the trailing slash from UPLOAD_DIR
        expected = config.UPLOAD_DIR.rstrip("/")
        assert (
            str(config.upload_dir) == expected
            or str(config.upload_dir) == config.UPLOAD_DIR
        )


class TestConfigAWSCredentials:
    """Tests for retrieving AWS credentials."""

    def test_get_aws_credentials_from_env(self):
        """AWS credentials are read from the environment."""
        from src.config import Config

        with patch.dict(
            os.environ,
            {
                "AWS_ACCESS_KEY_ID": "test-access-key",
                "AWS_SECRET_ACCESS_KEY": "test-secret-key",
                "AWS_SESSION_TOKEN": "test-session-token",
            },
        ):
            config = Config()
            credentials = config.get_aws_credentials()

            assert credentials["aws_access_key_id"] == "test-access-key"
            assert credentials["aws_secret_access_key"] == "test-secret-key"
            assert credentials["aws_session_token"] == "test-session-token"
            assert credentials["region_name"] == config.AWS_REGION

    def test_get_aws_credentials_missing(self):
        """Returns None when no AWS credentials are set."""
        from src.config import Config

        with patch.dict(os.environ, {}, clear=True):
            # Clear the environment for the test
            for key in [
                "AWS_ACCESS_KEY_ID",
                "AWS_SECRET_ACCESS_KEY",
                "AWS_SESSION_TOKEN",
            ]:
                os.environ.pop(key, None)

            config = Config()
            credentials = config.get_aws_credentials()

            assert credentials["aws_access_key_id"] is None
            assert credentials["aws_secret_access_key"] is None
            assert credentials["aws_session_token"] is None


class TestConfigDirectoryCreation:
    """Tests for directory creation."""

    def test_ensure_directories_creates_upload_dir(self):
        """The upload directory is created."""
        from src.config import Config

        with tempfile.TemporaryDirectory() as tmp_dir:
            config = Config()
            original_upload_dir = config.UPLOAD_DIR

            try:
                config.UPLOAD_DIR = f"{tmp_dir}/testuploads/"
                config._ensure_directories()

                assert Path(f"{tmp_dir}/testuploads").exists()
            finally:
                config.UPLOAD_DIR = original_upload_dir

    def test_ensure_directories_handles_existing(self):
        """An existing directory causes no problem."""
        from src.config import Config

        with tempfile.TemporaryDirectory() as tmp_dir:
            # Create the directory beforehand
            Path(f"{tmp_dir}/existinguploads").mkdir(parents=True)

            config = Config()
            original_upload_dir = config.UPLOAD_DIR

            try:
                config.UPLOAD_DIR = f"{tmp_dir}/existinguploads/"

                # No error is raised
                config._ensure_directories()

                assert Path(f"{tmp_dir}/existinguploads").exists()
            finally:
                config.UPLOAD_DIR = original_upload_dir


class TestConfigMemorySettings:
    """Tests for AgentCore Memory settings."""

    def test_default_memory_settings(self):
        """Default memory settings."""
        from src.config import Config

        # Clear the environment and explicitly set memory-related variables to None
        with patch.dict(
            os.environ,
            {"AGENTCORE_MEMORY_ID": "", "ENABLE_LONG_TERM_MEMORY": "false"},
            clear=True,
        ):
            config = Config()
            assert (
                config.AGENTCORE_MEMORY_ID is None or config.AGENTCORE_MEMORY_ID == ""
            )
            assert config.AGENTCORE_MEMORY_REGION == "us-east-1"
            assert config.ENABLE_LONG_TERM_MEMORY is False
            assert config.MEMORY_MAX_RESULTS == 5

    def test_agentcore_memory_id_from_env(self):
        """AGENTCORE_MEMORY_ID is read from the environment."""
        from src.config import Config

        with patch.dict(os.environ, {"AGENTCORE_MEMORY_ID": "test-memory-id-123"}):
            config = Config()
            assert config.AGENTCORE_MEMORY_ID == "test-memory-id-123"

    def test_agentcore_memory_region_from_env(self):
        """AGENTCORE_MEMORY_REGION is read from the environment."""
        from src.config import Config

        with patch.dict(os.environ, {"AGENTCORE_MEMORY_REGION": "ap-northeast-1"}):
            config = Config()
            assert config.AGENTCORE_MEMORY_REGION == "ap-northeast-1"

    def test_enable_long_term_memory_true(self):
        """ENABLE_LONG_TERM_MEMORY=true enables it."""
        from src.config import Config

        for value in ["true", "1", "yes", "TRUE", "True"]:
            with patch.dict(os.environ, {"ENABLE_LONG_TERM_MEMORY": value}):
                config = Config()
                assert config.ENABLE_LONG_TERM_MEMORY is True

    def test_enable_long_term_memory_false(self):
        """ENABLE_LONG_TERM_MEMORY=false disables it."""
        from src.config import Config

        for value in ["false", "0", "no", "FALSE", "False"]:
            with patch.dict(os.environ, {"ENABLE_LONG_TERM_MEMORY": value}):
                config = Config()
                assert config.ENABLE_LONG_TERM_MEMORY is False

    def test_memory_max_results_from_env(self):
        """MEMORY_MAX_RESULTS is read from the environment."""
        from src.config import Config

        with patch.dict(os.environ, {"MEMORY_MAX_RESULTS": "10"}):
            config = Config()
            assert config.MEMORY_MAX_RESULTS == 10


class TestDatasetAnalysisConcurrency:
    """Tests for the analyze_dataset concurrency setting."""

    def test_default_is_four(self):
        from src.config import Config

        with patch.dict(os.environ, {}, clear=True):
            config = Config()
            assert config.DATASET_ANALYSIS_MAX_CONCURRENT_QUERIES == 4

    def test_from_env(self):
        from src.config import Config

        with patch.dict(os.environ, {"DATASET_ANALYSIS_MAX_CONCURRENT_QUERIES": "8"}):
            config = Config()
            assert config.DATASET_ANALYSIS_MAX_CONCURRENT_QUERIES == 8

    def test_invalid_value_raises(self):
        from src.config import Config

        with patch.dict(os.environ, {"DATASET_ANALYSIS_MAX_CONCURRENT_QUERIES": "0"}):
            with pytest.raises(ValueError):
                Config()


class TestDuckdbLimits:
    """DUCKDB_MEMORY_LIMIT_MB / DUCKDB_THREADS."""

    def test_defaults(self):
        from src.config import Config

        with patch.dict(os.environ, {}, clear=True):
            config = Config()
            assert config.DUCKDB_MEMORY_LIMIT_MB == 1024
            assert config.DUCKDB_THREADS == 2

    @pytest.mark.parametrize("name", ["DUCKDB_MEMORY_LIMIT_MB", "DUCKDB_THREADS"])
    def test_from_env(self, name):
        from src.config import Config

        with patch.dict(os.environ, {name: "3"}):
            assert getattr(Config(), name) == 3

    @pytest.mark.parametrize("name", ["DUCKDB_MEMORY_LIMIT_MB", "DUCKDB_THREADS"])
    @pytest.mark.parametrize("value", ["0", "-1", "1GB"])
    def test_invalid_value_raises(self, name, value):
        from src.config import Config

        with patch.dict(os.environ, {name: value}):
            with pytest.raises(ValueError):
                Config()


class TestClosedFeatureSettings:
    """Per-feature values."""

    _NAMES = ("NEMOTRON_SOURCE", "NEMOTRON_DATASET_KEY", "DATA_AGENT_ALLOWED")

    def _config(self, **env: str):
        from src.config import Config

        base = {k: v for k, v in os.environ.items() if k not in self._NAMES}
        with patch.dict(os.environ, {**base, **env}, clear=True):
            return Config()

    def test_defaults_keep_the_current_behaviour(self):
        cfg = self._config()
        assert cfg.NEMOTRON_SOURCE == "huggingface"
        assert (
            cfg.NEMOTRON_DATASET_KEY
            == "persona-dataset/nemotron-personas-japan.parquet"  # gitleaks:allow
        )
        assert cfg.DATA_AGENT_ALLOWED is True

    def test_empty_values_fall_back_to_the_defaults(self):
        cfg = self._config(
            NEMOTRON_SOURCE="", NEMOTRON_DATASET_KEY="", DATA_AGENT_ALLOWED=""
        )
        assert cfg.NEMOTRON_SOURCE == "huggingface"
        assert cfg.NEMOTRON_DATASET_KEY.endswith("nemotron-personas-japan.parquet")
        assert cfg.DATA_AGENT_ALLOWED is True

    def test_closed_values_are_read_case_insensitively(self):
        cfg = self._config(
            NEMOTRON_SOURCE="S3",
            NEMOTRON_DATASET_KEY="closed/nemotron.parquet",
            DATA_AGENT_ALLOWED="FALSE",
        )
        assert cfg.NEMOTRON_SOURCE == "s3"
        assert cfg.NEMOTRON_DATASET_KEY == "closed/nemotron.parquet"
        assert cfg.DATA_AGENT_ALLOWED is False

    def test_data_agent_allowed_true(self):
        assert self._config(DATA_AGENT_ALLOWED="True").DATA_AGENT_ALLOWED is True

    @pytest.mark.parametrize(
        ("name", "value"),
        [("NEMOTRON_SOURCE", "ftp"), ("DATA_AGENT_ALLOWED", "maybe")],
    )
    def test_unknown_values_stop_the_start(self, name, value):
        with pytest.raises(ValueError, match=name):
            self._config(**{name: value})

    @pytest.mark.parametrize(
        "key",
        [
            "my key.parquet",
            "a+b.parquet",
            "/x.parquet",
            "a/../b.parquet",
            "a//b.parquet",
            "x.csv",
            "persona-dataset/custom/x.parquet",
            "persona-dataset/temp/x.parquet",
            "データ.parquet",
        ],
    )
    def test_malformed_dataset_key_stops_the_start(self, key):
        with pytest.raises(ValueError, match="NEMOTRON_DATASET_KEY"):
            self._config(NEMOTRON_DATASET_KEY=key)

    @pytest.mark.parametrize(
        "key",
        ["nemotron.parquet", "persona-dataset/closed/nemotron_v2-1.parquet"],
    )
    def test_well_formed_dataset_key_is_used(self, key):
        assert self._config(NEMOTRON_DATASET_KEY=key).NEMOTRON_DATASET_KEY == key


class TestAssetDeliverySetting:
    """The ASSET_DELIVERY delivery method."""

    def _config(self, **env: str):
        from src.config import Config

        base = {k: v for k, v in os.environ.items() if k != "ASSET_DELIVERY"}
        with patch.dict(os.environ, {**base, **env}, clear=True):
            return Config()

    @pytest.mark.parametrize("env", [{}, {"ASSET_DELIVERY": ""}])
    def test_default_is_presigned(self, env):
        assert self._config(**env).ASSET_DELIVERY == "presigned"

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("proxy", "proxy"), ("PROXY", "proxy"), (" Presigned ", "presigned")],
    )
    def test_values_are_read_case_insensitively(self, value, expected):
        assert self._config(ASSET_DELIVERY=value).ASSET_DELIVERY == expected

    @pytest.mark.parametrize("value", ["direct", "s3", "true"])
    def test_unknown_value_stops_the_start(self, value):
        with pytest.raises(ValueError, match="ASSET_DELIVERY") as info:
            self._config(ASSET_DELIVERY=value)
        assert value in str(info.value)


class TestInferenceScopeSetting:
    """The INFERENCE_SCOPE inference scope for closed-network support."""

    _MODEL_KEYS = ("BEDROCK_MODEL_ID", "AGENT_MODEL_ID", "SURVEY_MODEL_ID")

    def _config(self, **env: str):
        from src.config import Config

        drop = {
            "INFERENCE_SCOPE",
            "ENABLE_ADDITIONAL_PERSONA_MODELS",
            *self._MODEL_KEYS,
        }
        base = {k: v for k, v in os.environ.items() if k not in drop}
        with patch.dict(os.environ, {**base, **env}, clear=True):
            return Config()

    @pytest.mark.parametrize("env", [{}, {"INFERENCE_SCOPE": ""}])
    def test_default_is_global_with_the_global_model_ids(self, env):
        cfg = self._config(**env)
        assert cfg.INFERENCE_SCOPE == "global"
        assert cfg.BEDROCK_MODEL_ID == "global.anthropic.claude-sonnet-5-5"
        assert cfg.AGENT_MODEL_ID == "global.anthropic.claude-haiku-5-5"
        assert cfg.SURVEY_MODEL_ID == "global.anthropic.claude-haiku-5-5"

    @pytest.mark.parametrize("value", ["jp", "JP", " Jp "])
    def test_jp_is_read_case_insensitively(self, value):
        assert self._config(INFERENCE_SCOPE=value).INFERENCE_SCOPE == "jp"

    @pytest.mark.parametrize("value", ["us", "world", "japan"])
    def test_unknown_value_stops_the_start(self, value):
        with pytest.raises(ValueError, match="INFERENCE_SCOPE") as info:
            self._config(INFERENCE_SCOPE=value)
        assert value in str(info.value)

    def test_jp_with_additional_models_stops_the_start(self):
        with pytest.raises(ValueError) as info:
            self._config(INFERENCE_SCOPE="jp", ENABLE_ADDITIONAL_PERSONA_MODELS="true")
        assert "INFERENCE_SCOPE" in str(info.value)
        assert "ENABLE_ADDITIONAL_PERSONA_MODELS" in str(info.value)

    def test_global_with_additional_models_is_allowed(self):
        cfg = self._config(ENABLE_ADDITIONAL_PERSONA_MODELS="true")
        assert cfg.ENABLE_ADDITIONAL_PERSONA_MODELS is True
        assert cfg.INFERENCE_SCOPE == "global"

    def test_jp_without_model_env_uses_the_jp_defaults(self):
        cfg = self._config(INFERENCE_SCOPE="jp")
        assert cfg.BEDROCK_MODEL_ID == "jp.anthropic.claude-haiku-5-5"
        assert cfg.AGENT_MODEL_ID == "jp.anthropic.claude-haiku-5-5"
        assert cfg.SURVEY_MODEL_ID == "jp.anthropic.claude-haiku-5-5"

    def test_explicit_model_env_is_used_as_is_even_in_jp(self):
        cfg = self._config(
            INFERENCE_SCOPE="jp",
            BEDROCK_MODEL_ID="global.anthropic.claude-sonnet-5",
            AGENT_MODEL_ID="custom.agent-model",
            SURVEY_MODEL_ID="global.anthropic.claude-haiku-5-5",
        )
        assert cfg.BEDROCK_MODEL_ID == "global.anthropic.claude-sonnet-5"
        assert cfg.AGENT_MODEL_ID == "custom.agent-model"
        assert cfg.SURVEY_MODEL_ID == "global.anthropic.claude-haiku-5-5"

    def test_empty_model_env_means_the_scope_default(self):
        cfg = self._config(INFERENCE_SCOPE="jp", AGENT_MODEL_ID="")
        assert cfg.AGENT_MODEL_ID == "jp.anthropic.claude-haiku-5-5"


class TestSurveyRunnerSettings:
    """Settings for the survey execution platform."""

    _KEYS = (
        "SURVEY_STATE_MACHINE_ARN",
        "SURVEY_RUN_LEASE_TABLE_NAME",
        "SURVEY_EXECUTION_TIMEOUT_SECONDS",
    )

    def _config(self, **env: str):
        from src.config import Config

        base = {k: v for k, v in os.environ.items() if k not in self._KEYS}
        with patch.dict(os.environ, {**base, **env}, clear=True):
            return Config()

    def test_values_are_read(self):
        cfg = self._config(
            SURVEY_STATE_MACHINE_ARN="arn:aws:states:r:1:stateMachine:sm",
            SURVEY_RUN_LEASE_TABLE_NAME="AIPersona-SurveyRunLease",
            SURVEY_EXECUTION_TIMEOUT_SECONDS="3600",
        )
        assert cfg.SURVEY_STATE_MACHINE_ARN == "arn:aws:states:r:1:stateMachine:sm"
        assert cfg.SURVEY_RUN_LEASE_TABLE_NAME == "AIPersona-SurveyRunLease"
        assert cfg.SURVEY_EXECUTION_TIMEOUT_SECONDS == 3600
        assert cfg.survey_runner_configured

    def test_timeout_defaults_to_two_hours(self):
        """The default equals the state machine's default TimeoutSeconds, 7200 seconds."""
        assert self._config().SURVEY_EXECUTION_TIMEOUT_SECONDS == 7200

    @pytest.mark.parametrize(
        "env",
        [
            {},
            {"SURVEY_STATE_MACHINE_ARN": "arn:aws:states:r:1:stateMachine:sm"},
            {"SURVEY_RUN_LEASE_TABLE_NAME": "Lease"},
            {"SURVEY_STATE_MACHINE_ARN": "", "SURVEY_RUN_LEASE_TABLE_NAME": "Lease"},
        ],
    )
    def test_not_configured_when_either_is_missing(self, env):
        """If either is missing, the survey is not run (local execution)."""
        assert not self._config(**env).survey_runner_configured

    @pytest.mark.parametrize("value", ["0", "-1", "abc"])
    def test_bad_timeout_stops_the_start(self, value):
        with pytest.raises(ValueError, match="SURVEY_EXECUTION_TIMEOUT_SECONDS"):
            self._config(SURVEY_EXECUTION_TIMEOUT_SECONDS=value)


class TestConfigInsightCategories:
    """Tests for insight category settings."""

    def test_get_default_insight_categories(self):
        """The default insight categories can be retrieved."""
        from src.config import Config
        from src.models.insight_category import InsightCategory

        config = Config()
        categories = config.get_default_insight_categories()

        assert len(categories) == 5
        assert all(isinstance(cat, InsightCategory) for cat in categories)

    def test_default_insight_categories_content(self):
        """Contents of the default insight categories."""
        from src.config import Config

        config = Config()
        categories = config.get_default_insight_categories()

        category_names = [cat.name for cat in categories]
        assert "顧客ニーズ" in category_names
        assert "市場機会" in category_names
        assert "商品開発" in category_names
        assert "マーケティング" in category_names
        assert "その他" in category_names

        # Every category has a description
        assert all(len(cat.description) > 0 for cat in categories)


class TestTableNames:
    """Physical names per table.

    The App stack passes the CDK-generated names via environment variables.
    When absent (local .env), they are built from DYNAMODB_TABLE_PREFIX.
    """

    def test_explicit_table_name_wins(self):
        from src.config import Config

        with patch.dict(
            os.environ,
            {
                "DYNAMODB_TABLE_PREFIX": "Local",
                "PERSONAS_TABLE_NAME": "AIPersonaDev-Data-PersonasABC123",
            },
            clear=True,
        ):
            config = Config()
            assert config.table_name("Personas") == "AIPersonaDev-Data-PersonasABC123"
            assert config.table_name("Discussions") == "Local_Discussions"

    def test_prefix_is_the_fallback_for_every_table(self):
        from src.config import TABLE_NAME_SETTINGS, Config

        with patch.dict(os.environ, {"DYNAMODB_TABLE_PREFIX": "Local"}, clear=True):
            config = Config()
            names = {kind: config.table_name(kind) for kind in TABLE_NAME_SETTINGS}
        # The two old binding tables are not read (merged into PersonaBindings)
        assert len(names) == 8
        assert names["Jobs"] == "Local_Jobs"
        assert "PersonaKBBindings" not in names
        assert "PersonaDatasetBindings" not in names

    def test_unknown_table_kind_is_an_error(self):
        from src.config import Config

        with pytest.raises(KeyError):
            Config().table_name("Sessions")


class TestResourceSharesTableName:
    """Physical name of ResourceShares (a separate item from TABLE_NAME_SETTINGS)."""

    def test_falls_back_to_the_prefix(self):
        from src.config import Config

        with patch.dict(os.environ, {"DYNAMODB_TABLE_PREFIX": "Local"}, clear=True):
            config = Config()
        assert config.RESOURCE_SHARES_TABLE_NAME == "Local_ResourceShares"

    def test_reads_the_cdk_name(self):
        from src.config import Config

        with patch.dict(
            os.environ, {"RESOURCE_SHARES_TABLE_NAME": "Data-SharesXYZ"}, clear=True
        ):
            config = Config()
        assert config.RESOURCE_SHARES_TABLE_NAME == "Data-SharesXYZ"

    def test_is_not_one_of_the_bulk_granted_tables(self):
        from src.config import TABLE_NAME_SETTINGS, Config

        assert "ResourceShares" not in TABLE_NAME_SETTINGS
        with patch.dict(os.environ, {}, clear=True):
            with pytest.raises(KeyError):
                Config().table_name("ResourceShares")


class TestPersonaU5Tables:
    """Physical names of the two persona tables and the candidate retention time."""

    @pytest.mark.parametrize(
        ("setting", "suffix"),
        [
            ("PERSONA_CANDIDATES_TABLE_NAME", "PersonaCandidates"),
            ("PERSONA_BINDINGS_TABLE_NAME", "PersonaBindings"),
        ],
    )
    def test_falls_back_to_the_prefix(self, setting, suffix):
        from src.config import Config

        with patch.dict(os.environ, {"DYNAMODB_TABLE_PREFIX": "Local"}, clear=True):
            config = Config()
        assert getattr(config, setting) == f"Local_{suffix}"

    @pytest.mark.parametrize(
        "setting", ["PERSONA_CANDIDATES_TABLE_NAME", "PERSONA_BINDINGS_TABLE_NAME"]
    )
    def test_reads_the_cdk_name(self, setting):
        from src.config import Config

        with patch.dict(os.environ, {setting: "Data-TableXYZ"}, clear=True):
            config = Config()
        assert getattr(config, setting) == "Data-TableXYZ"

    def test_new_tables_are_not_bulk_granted(self):
        from src.config import TABLE_NAME_SETTINGS

        assert "PersonaCandidates" not in TABLE_NAME_SETTINGS
        assert "PersonaBindings" not in TABLE_NAME_SETTINGS

    def test_candidates_live_eight_hours_by_default(self):
        from src.config import Config

        with patch.dict(os.environ, {}, clear=True):
            assert Config().PERSONA_CACHE_TTL_SECONDS == 28800


class TestDiscussionInterviewTables:
    """Physical names of the four discussion tables."""

    @pytest.mark.parametrize(
        ("setting", "suffix"),
        [
            ("DISCUSSION_MESSAGES_TABLE_NAME", "DiscussionMessages"),
            ("DISCUSSION_REPORTS_TABLE_NAME", "DiscussionReports"),
            ("INTERVIEW_SESSIONS_TABLE_NAME", "InterviewSessions"),
            ("INTERVIEW_MESSAGES_TABLE_NAME", "InterviewMessages"),
        ],
    )
    def test_falls_back_to_the_prefix(self, setting, suffix):
        from src.config import Config

        with patch.dict(os.environ, {"DYNAMODB_TABLE_PREFIX": "Local"}, clear=True):
            config = Config()
        assert getattr(config, setting) == f"Local_{suffix}"

    @pytest.mark.parametrize(
        "setting",
        [
            "DISCUSSION_MESSAGES_TABLE_NAME",
            "DISCUSSION_REPORTS_TABLE_NAME",
            "INTERVIEW_SESSIONS_TABLE_NAME",
            "INTERVIEW_MESSAGES_TABLE_NAME",
        ],
    )
    def test_reads_the_cdk_name(self, setting):
        from src.config import Config

        with patch.dict(os.environ, {setting: "Data-TableXYZ"}, clear=True):
            config = Config()
        assert getattr(config, setting) == "Data-TableXYZ"

    def test_new_tables_are_not_bulk_granted(self):
        from src.config import TABLE_NAME_SETTINGS

        for kind in (
            "DiscussionMessages",
            "DiscussionReports",
            "InterviewSessions",
            "InterviewMessages",
        ):
            assert kind not in TABLE_NAME_SETTINGS


class TestCustomPersonaDataTable:
    """Physical name of CustomPersonaData (same shape as the discussion tables)."""

    def test_falls_back_to_the_prefix(self):
        from src.config import Config

        with patch.dict(os.environ, {"DYNAMODB_TABLE_PREFIX": "Local"}, clear=True):
            config = Config()
        assert config.CUSTOM_PERSONA_DATA_TABLE_NAME == "Local_CustomPersonaData"

    def test_reads_the_cdk_name(self):
        from src.config import Config

        with patch.dict(
            os.environ, {"CUSTOM_PERSONA_DATA_TABLE_NAME": "Data-Custom1"}, clear=True
        ):
            config = Config()
        assert config.CUSTOM_PERSONA_DATA_TABLE_NAME == "Data-Custom1"

    def test_is_not_bulk_granted(self):
        from src.config import TABLE_NAME_SETTINGS

        assert "CustomPersonaData" not in TABLE_NAME_SETTINGS


class TestPasswordPolicySettings:
    """The five password rules are read only when AUTH_MODE=admin_api."""

    _ENV = {
        "PASSWORD_MIN_LENGTH": "10",
        "PASSWORD_REQUIRE_UPPERCASE": "true",
        "PASSWORD_REQUIRE_LOWERCASE": "false",
        "PASSWORD_REQUIRE_DIGITS": "true",
        "PASSWORD_REQUIRE_SYMBOLS": "false",
    }

    def test_admin_api_reads_the_five_settings_as_given(self):
        from src.config import Config

        with patch.dict(os.environ, {**self._ENV, "AUTH_MODE": "admin_api"}):
            cfg = Config()
        assert cfg.PASSWORD_MIN_LENGTH == "10"
        assert cfg.PASSWORD_REQUIRE_UPPERCASE == "true"
        assert cfg.PASSWORD_REQUIRE_LOWERCASE == "false"
        assert cfg.PASSWORD_REQUIRE_DIGITS == "true"
        assert cfg.PASSWORD_REQUIRE_SYMBOLS == "false"
        assert cfg.password_policy_settings() == self._ENV

    @pytest.mark.parametrize("mode", ["oidc", "local"])
    def test_other_modes_do_not_read_them(self, mode):
        from src.config import Config

        with patch.dict(os.environ, {**self._ENV, "AUTH_MODE": mode}):
            cfg = Config()
        assert cfg.PASSWORD_MIN_LENGTH is None
        assert cfg.PASSWORD_REQUIRE_SYMBOLS is None
        assert set(cfg.password_policy_settings().values()) == {None}

    def test_missing_settings_stay_unset_for_the_startup_check(self):
        from src.config import Config

        env = {k: v for k, v in self._ENV.items() if k != "PASSWORD_MIN_LENGTH"}
        with patch.dict(os.environ, {**env, "AUTH_MODE": "admin_api"}, clear=True):
            cfg = Config()
        assert cfg.PASSWORD_MIN_LENGTH is None


class TestAdvancedGenerationSettings:
    """Settings of advanced generation (beta)."""

    _NAMES = (
        "ENABLE_ADVANCED_GENERATION",
        "CODE_INTERPRETER_ID",
        "ADVANCED_GENERATION_MODEL_ID",
        "ADVANCED_GENERATION_MAX_CONCURRENT",
        "SOURCE_FILES_TABLE_NAME",
        "ADVANCED_GENERATIONS_TABLE_NAME",
        "APP_SETTINGS_TABLE_NAME",
        "BEDROCK_MODEL_ID",
        "ADVANCED_EVIDENCE_MODEL_ID",
    )

    def _config(self, **env: str):
        from src.config import Config

        base = {k: v for k, v in os.environ.items() if k not in self._NAMES}
        with patch.dict(os.environ, {**base, **env}, clear=True):
            return Config()

    def test_defaults(self):
        cfg = self._config()
        assert cfg.ENABLE_ADVANCED_GENERATION is True
        assert cfg.CODE_INTERPRETER_ID == ""
        assert cfg.ADVANCED_GENERATION_MAX_CONCURRENT == 3
        assert cfg.ADVANCED_GENERATION_MODEL_ID == cfg.BEDROCK_MODEL_ID

    def test_limits_match_the_reliability_requirements(self):
        cfg = self._config()
        assert cfg.ADVANCED_UPLOAD_MAX_BYTES == 1_000_000_000
        assert cfg.ADVANCED_UPLOAD_MAX_FILES == 10
        assert cfg.ADVANCED_UPLOAD_PART_SIZE_BYTES == 16 * 1024 * 1024
        assert cfg.ADVANCED_UPLOAD_URL_EXPIRATION_SECONDS == 3600
        assert cfg.ADVANCED_UPLOAD_URL_REFRESH_MAX == 24
        assert cfg.ADVANCED_UPLOAD_PENDING_MAX_SECONDS == 24 * 3600
        assert cfg.ADVANCED_UPLOAD_INSPECT_RETRY_SECONDS == 15 * 60
        assert cfg.ADVANCED_INSPECT_BYTES == 4 * 1024 * 1024
        assert cfg.ADVANCED_GENERATION_TIMEOUT_SECONDS == 60 * 60
        assert cfg.ADVANCED_GENERATION_PREPARE_TIMEOUT_SECONDS == 20 * 60
        assert cfg.ADVANCED_GENERATION_MODEL_MIN_REMAINING_SECONDS == 10 * 60
        assert cfg.ADVANCED_GENERATION_LOCK_SECONDS == 75 * 60
        # 60 minutes of work + 60 minutes of plan waits + 10 spare
        assert cfg.ADVANCED_GENERATION_SESSION_TIMEOUT_SECONDS == 7800
        assert cfg.ADVANCED_GENERATION_HEARTBEAT_SECONDS == 30
        assert cfg.ADVANCED_GENERATION_RESULT_READABLE_SECONDS == 24 * 3600
        assert cfg.ADVANCED_GENERATION_ITEM_TTL_SECONDS == 48 * 3600
        assert cfg.ADVANCED_GENERATION_DOWNLOAD_URL_SECONDS == 900
        assert cfg.ADVANCED_GENERATION_ITEM_MAX_BYTES == 64 * 1024
        assert cfg.ADVANCED_GENERATION_PART_MAX_BYTES == 100 * 1024
        assert cfg.ADVANCED_GENERATION_PARTS_TOTAL_MAX_BYTES == 2 * 1024 * 1024
        assert cfg.ADVANCED_TOOL_MAX_CALLS == 30
        assert cfg.ADVANCED_TOOL_MAX_TOTAL_SECONDS == 20 * 60
        assert cfg.ADVANCED_TOOL_MAX_OUTPUT_CHARS == 20_000

    def test_detailed_analysis_limits(self):
        # AI-written code, tables and the join check
        cfg = self._config()
        assert cfg.ADVANCED_RUN_CODE_MAX_FAILURES == 5
        assert cfg.ADVANCED_RUN_CODE_TIMEOUT_SECONDS == 120
        assert cfg.ADVANCED_RUN_CODE_MAX_CHARS == 20_000
        assert cfg.ADVANCED_MAX_TABLES == 3
        assert cfg.ADVANCED_JOIN_MIN_MATCH_RATE == 0.5
        assert cfg.ADVANCED_JOIN_CHECK_TIMEOUT_SECONDS == 120

    def test_generation_control_values(self):
        # 15 minutes per plan card, 60 in total, stalled after
        # 5 minutes without a heartbeat, requests read every 5 seconds
        cfg = self._config()
        assert cfg.ADVANCED_GENERATION_PLAN_WAIT_SECONDS == 900
        assert cfg.ADVANCED_GENERATION_PLAN_WAIT_TOTAL_SECONDS == 3600
        assert cfg.ADVANCED_GENERATION_STALL_SECONDS == 300
        assert cfg.ADVANCED_GENERATION_CONTROL_POLL_SECONDS == 5

    def test_prepare_progress_is_read_every_five_seconds(self):
        # The preparation's progress file is read at most 5 s apart
        cfg = self._config()
        assert cfg.ADVANCED_GENERATION_PREPARE_POLL_SECONDS == 5

    def test_table_analysis_depth_constants(self):
        # 1% bad-row limit, 10 rows per persona, 60 s notice
        cfg = self._config()
        assert cfg.ADVANCED_SOURCE_MAX_EXCLUDED_PERCENT == 1
        assert cfg.ADVANCED_MIN_ROWS_PER_PERSONA == 10
        assert cfg.ADVANCED_GENERATION_PREPARE_NOTICE_SECONDS == 60

    def test_document_limits(self):
        # Document and evidence limits; the sandbox gets them as args
        cfg = self._config()
        assert cfg.ADVANCED_DOCUMENT_MAX_BYTES == 100_000_000
        assert cfg.ADVANCED_INSPECT_TAIL_BYTES == 1024 * 1024
        assert cfg.ADVANCED_DOCUMENT_CHARS_PER_MB_PDF > 0
        assert cfg.ADVANCED_DOCUMENT_CHARS_PER_MB_DOCX > 0
        assert cfg.ADVANCED_DOCUMENT_CHUNK_CHARS == 15_000
        assert cfg.ADVANCED_DOCUMENT_CHUNK_OVERLAP_CHARS == 500
        assert cfg.ADVANCED_DOCUMENT_MAX_TOTAL_CHARS == 2_000_000
        # Step 1: stdout of Code Interpreter returned 4,000,000 characters
        # whole, so one transfer is 10,000 characters (under the 20,000 cut)
        assert cfg.ADVANCED_DOCUMENT_TRANSFER_CHARS == 10_000
        assert cfg.ADVANCED_EVIDENCE_MAX_CONCURRENT == 4
        assert cfg.ADVANCED_EVIDENCE_PER_CHUNK_MAX == 20
        assert cfg.ADVANCED_EVIDENCE_QUOTE_MAX_CHARS == 200
        assert cfg.ADVANCED_EVIDENCE_QUOTE_MIN_CHARS == 10
        assert cfg.ADVANCED_EVIDENCE_VERIFY_BATCH == 50
        assert cfg.ADVANCED_EVIDENCE_MAX_RETRIES == 2
        assert cfg.ADVANCED_EVIDENCE_RETRY_BASE_SECONDS == 2

    def test_evidence_model_follows_the_survey_model(self):
        cfg = self._config(SURVEY_MODEL_ID="light-model")
        assert cfg.ADVANCED_EVIDENCE_MODEL_ID == "light-model"

    def test_evidence_model_overrides_the_default(self):
        cfg = self._config(
            SURVEY_MODEL_ID="light-model", ADVANCED_EVIDENCE_MODEL_ID="model-e"
        )
        assert cfg.ADVANCED_EVIDENCE_MODEL_ID == "model-e"

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("true", True), ("FALSE", False), ("1", True), ("0", False), ("", True)],
    )
    def test_enable_is_read(self, value, expected):
        assert (
            self._config(ENABLE_ADVANCED_GENERATION=value).ENABLE_ADVANCED_GENERATION
            is expected
        )

    def test_unknown_enable_value_stops_the_start(self):
        with pytest.raises(ValueError, match="ENABLE_ADVANCED_GENERATION"):
            self._config(ENABLE_ADVANCED_GENERATION="maybe")

    def test_code_interpreter_id_is_read_and_stripped(self):
        cfg = self._config(CODE_INTERPRETER_ID="  ci-abc123  ")
        assert cfg.CODE_INTERPRETER_ID == "ci-abc123"

    def test_model_id_overrides_the_default(self):
        cfg = self._config(ADVANCED_GENERATION_MODEL_ID="model-x")
        assert cfg.ADVANCED_GENERATION_MODEL_ID == "model-x"

    def test_model_id_follows_bedrock_model_id(self):
        cfg = self._config(BEDROCK_MODEL_ID="base-model")
        assert cfg.ADVANCED_GENERATION_MODEL_ID == "base-model"

    def test_max_concurrent_from_env(self):
        assert (
            self._config(
                ADVANCED_GENERATION_MAX_CONCURRENT="5"
            ).ADVANCED_GENERATION_MAX_CONCURRENT
            == 5
        )

    @pytest.mark.parametrize("value", ["0", "-1", "x"])
    def test_bad_max_concurrent_stops_the_start(self, value):
        with pytest.raises(ValueError, match="ADVANCED_GENERATION_MAX_CONCURRENT"):
            self._config(ADVANCED_GENERATION_MAX_CONCURRENT=value)

    @pytest.mark.parametrize(
        ("setting", "suffix"),
        [
            ("SOURCE_FILES_TABLE_NAME", "SourceFiles"),
            ("ADVANCED_GENERATIONS_TABLE_NAME", "AdvancedGenerations"),
            ("APP_SETTINGS_TABLE_NAME", "AppSettings"),
        ],
    )
    def test_table_falls_back_to_the_prefix(self, setting, suffix):
        cfg = self._config(DYNAMODB_TABLE_PREFIX="Local")
        assert getattr(cfg, setting) == f"Local_{suffix}"

    @pytest.mark.parametrize(
        "setting",
        [
            "SOURCE_FILES_TABLE_NAME",
            "ADVANCED_GENERATIONS_TABLE_NAME",
            "APP_SETTINGS_TABLE_NAME",
        ],
    )
    def test_table_reads_the_cdk_name(self, setting):
        assert getattr(self._config(**{setting: "Data-T1"}), setting) == "Data-T1"

    def test_new_tables_are_not_bulk_granted(self):
        from src.config import TABLE_NAME_SETTINGS

        for kind in ("SourceFiles", "AdvancedGenerations", "AppSettings"):
            assert kind not in TABLE_NAME_SETTINGS
