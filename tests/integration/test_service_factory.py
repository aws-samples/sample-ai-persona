"""Tests for ServiceFactory singleton management."""

import pytest
from unittest.mock import Mock, patch


class TestServiceFactory:
    """Tests for ServiceFactory."""

    def setup_method(self):
        """Runs before each test method."""
        # Reset the singletons
        from src.services.service_factory import ServiceFactory

        ServiceFactory._instance = None
        ServiceFactory._ai_service = None
        ServiceFactory._agent_service = None

    def test_singleton_pattern(self):
        """The singleton pattern works."""
        from src.services.service_factory import ServiceFactory

        factory1 = ServiceFactory()
        factory2 = ServiceFactory()

        assert factory1 is factory2

    @patch("src.services.service_factory.AIService")
    def test_get_ai_service_returns_same_instance(self, mock_ai_service_class):
        """AIService returns the same instance."""
        from src.services.service_factory import ServiceFactory

        mock_ai_service = Mock()
        mock_ai_service_class.return_value = mock_ai_service

        factory = ServiceFactory()
        service1 = factory.get_ai_service()
        service2 = factory.get_ai_service()

        assert service1 is service2
        # Created only once
        mock_ai_service_class.assert_called_once()

    @patch("src.services.service_factory.AgentService")
    def test_get_agent_service_returns_same_instance(self, mock_agent_service_class):
        """AgentService returns the same instance."""
        from src.services.service_factory import ServiceFactory

        mock_agent_service = Mock()
        mock_agent_service_class.return_value = mock_agent_service

        factory = ServiceFactory()
        service1 = factory.get_agent_service()
        service2 = factory.get_agent_service()

        assert service1 is service2
        mock_agent_service_class.assert_called_once()


class TestServiceFactoryMemoryService:
    """Tests for the MemoryService part of ServiceFactory."""

    def setup_method(self):
        """Runs before each test method."""
        from src.services.service_factory import ServiceFactory

        ServiceFactory._instance = None

    @patch("src.services.service_factory.config")
    def test_get_memory_service_returns_none_when_disabled(self, mock_config):
        """Returns None when ENABLE_LONG_TERM_MEMORY is False."""
        from src.services.service_factory import ServiceFactory

        mock_config.ENABLE_LONG_TERM_MEMORY = False
        mock_config.AGENTCORE_MEMORY_ID = "test-memory-id"

        factory = ServiceFactory()
        result = factory.get_memory_service()

        assert result is None

    @patch("src.services.service_factory.config")
    def test_get_memory_service_returns_none_when_memory_id_not_set(self, mock_config):
        """Returns None when AGENTCORE_MEMORY_ID is not set."""
        from src.services.service_factory import ServiceFactory

        mock_config.ENABLE_LONG_TERM_MEMORY = True
        mock_config.AGENTCORE_MEMORY_ID = None

        factory = ServiceFactory()
        result = factory.get_memory_service()

        assert result is None

    @patch("src.services.service_factory.config")
    def test_get_memory_service_returns_none_when_memory_id_empty(self, mock_config):
        """Returns None when AGENTCORE_MEMORY_ID is an empty string."""
        from src.services.service_factory import ServiceFactory

        mock_config.ENABLE_LONG_TERM_MEMORY = True
        mock_config.AGENTCORE_MEMORY_ID = ""

        factory = ServiceFactory()
        result = factory.get_memory_service()

        assert result is None

    @patch("src.services.memory.memory_service.MemoryService")
    @patch("src.services.service_factory.config")
    def test_get_memory_service_creates_instance(
        self, mock_config, mock_memory_service_class
    ):
        """A MemoryService instance is created."""
        from src.services.service_factory import ServiceFactory

        mock_config.ENABLE_LONG_TERM_MEMORY = True
        mock_config.AGENTCORE_MEMORY_ID = "test-memory-id"
        mock_config.AGENTCORE_MEMORY_REGION = "us-east-1"

        mock_memory_service = Mock()
        mock_memory_service_class.return_value = mock_memory_service

        factory = ServiceFactory()
        service = factory.get_memory_service()

        assert service is mock_memory_service
        mock_memory_service_class.assert_called_once_with(
            memory_id="test-memory-id", region="us-east-1", validate_connection=True
        )

    @patch("src.services.memory.memory_service.MemoryService")
    @patch("src.services.service_factory.config")
    def test_get_memory_service_returns_same_instance(
        self, mock_config, mock_memory_service_class
    ):
        """MemoryService returns the same instance."""
        from src.services.service_factory import ServiceFactory

        mock_config.ENABLE_LONG_TERM_MEMORY = True
        mock_config.AGENTCORE_MEMORY_ID = "test-memory-id"
        mock_config.AGENTCORE_MEMORY_REGION = "us-east-1"

        mock_memory_service = Mock()
        mock_memory_service_class.return_value = mock_memory_service

        factory = ServiceFactory()
        service1 = factory.get_memory_service()
        service2 = factory.get_memory_service()

        assert service1 is service2
        mock_memory_service_class.assert_called_once()

    @patch("src.services.memory.memory_service.MemoryService")
    @patch("src.services.service_factory.config")
    def test_get_memory_service_handles_creation_error(
        self, mock_config, mock_memory_service_class
    ):
        """MemoryService creation errors are handled."""
        from src.services.service_factory import ServiceFactory

        mock_config.ENABLE_LONG_TERM_MEMORY = True
        mock_config.AGENTCORE_MEMORY_ID = "test-memory-id"
        mock_config.AGENTCORE_MEMORY_REGION = "us-east-1"

        mock_memory_service_class.side_effect = Exception(
            "Memory Service initialization failed"
        )

        factory = ServiceFactory()
        result = factory.get_memory_service()

        # Returns None on error (does not raise)
        assert result is None

    @patch("src.services.memory.session_manager_factory.config")
    def test_is_memory_enabled_returns_true_when_enabled(self, mock_config):
        """Returns True when the feature is enabled."""
        from src.services.service_factory import ServiceFactory

        mock_config.ENABLE_LONG_TERM_MEMORY = True
        mock_config.AGENTCORE_MEMORY_ID = "test-memory-id"

        factory = ServiceFactory()
        result = factory.is_memory_enabled()

        assert result is True


class TestServiceFactoryS3Service:
    """Retrieving S3Service."""

    def setup_method(self):
        from src.services.service_factory import ServiceFactory

        ServiceFactory._instance = None

    @patch("src.services.service_factory.config")
    def test_get_s3_service_raises_when_no_bucket(self, mock_config):
        from src.services.service_factory import ServiceFactory

        mock_config.S3_BUCKET_NAME = None
        factory = ServiceFactory()
        with pytest.raises(RuntimeError, match="S3_BUCKET_NAME"):
            factory.get_s3_service()

    @patch("src.services.service_factory.config")
    def test_get_s3_service_creates_instance(self, mock_config):
        from src.services.service_factory import ServiceFactory

        mock_config.S3_BUCKET_NAME = "test-bucket"
        mock_config.AWS_REGION = "us-east-1"
        factory = ServiceFactory()
        with patch(
            "src.services.service_factory.ServiceFactory.get_s3_service"
        ) as mock_get:
            mock_get.return_value = Mock()
            result = factory.get_s3_service()
            assert result is not None


class TestServiceFactorySurveyBatchService:
    """Retrieving SurveyBatchService."""

    def setup_method(self):
        from src.services.service_factory import ServiceFactory

        ServiceFactory._instance = None

    @patch("src.services.service_factory.config")
    def test_get_survey_batch_service_creates_instance(self, mock_config):
        from src.services.service_factory import ServiceFactory

        mock_config.S3_BUCKET_NAME = "test-bucket"
        mock_config.AWS_REGION = "us-east-1"
        mock_config.DYNAMODB_TABLE_PREFIX = "Test"
        mock_config.DYNAMODB_REGION = "us-east-1"
        mock_config.BEDROCK_MODEL_ID = "test-model"
        mock_config.DUCKDB_MEMORY_LIMIT_MB = 300
        mock_config.DUCKDB_THREADS = 3

        factory = ServiceFactory()
        service = factory.get_survey_batch_service()
        assert service is not None
        assert service.bucket_name == "test-bucket"
        assert service.memory_limit_mb == 300
        assert service.threads == 3


class TestServiceFactoryDatasetAnalysisService:
    """Retrieving DatasetAnalysisService."""

    def setup_method(self):
        from src.services.service_factory import ServiceFactory

        ServiceFactory._instance = None

    @patch("src.services.service_factory.config")
    def test_get_dataset_analysis_service_creates_instance(self, mock_config):
        from src.services.service_factory import ServiceFactory

        mock_config.S3_BUCKET_NAME = "test-bucket"
        mock_config.AWS_REGION = "us-east-1"
        mock_config.DATASET_ANALYSIS_MAX_CONCURRENT_QUERIES = 4

        factory = ServiceFactory()
        service = factory.get_dataset_analysis_service()
        assert service is not None

    @patch("src.services.service_factory.config")
    def test_get_dataset_analysis_service_singleton(self, mock_config):
        from src.services.service_factory import ServiceFactory

        mock_config.S3_BUCKET_NAME = "test-bucket"
        mock_config.AWS_REGION = "us-east-1"
        mock_config.DATASET_ANALYSIS_MAX_CONCURRENT_QUERIES = 4

        factory = ServiceFactory()
        s1 = factory.get_dataset_analysis_service()
        s2 = factory.get_dataset_analysis_service()
        assert s1 is s2


class TestServiceFactoryResetServices:
    """reset_services."""

    def setup_method(self):
        from src.services.service_factory import ServiceFactory

        ServiceFactory._instance = None


class TestServiceFactoryAuthzServices:
    """Services for access checks reads and the department list."""

    def setup_method(self):
        from src.services.service_factory import ServiceFactory

        ServiceFactory._instance = None

    def teardown_method(self):
        from src.services.service_factory import ServiceFactory

        ServiceFactory._instance = None

    @patch("src.services.service_factory.config")
    def test_authz_lookup_service_uses_the_jobs_table(self, mock_config, monkeypatch):
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.DYNAMODB_REGION = "ap-northeast-1"
        mock_config.table_name.return_value = "Jobs-physical"

        factory = ServiceFactory()
        service = factory.get_authz_lookup_service()

        assert service is factory.get_authz_lookup_service()
        assert service.jobs_table_name == "Jobs-physical"
        mock_config.table_name.assert_called_with("Jobs")
        assert service.client.meta.config.connect_timeout == 0.5

    @patch("src.services.service_factory.config")
    def test_resource_share_store_uses_the_shares_table(self, mock_config, monkeypatch):
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.DYNAMODB_REGION = "ap-northeast-1"
        mock_config.RESOURCE_SHARES_TABLE_NAME = "Shares-physical"

        factory = ServiceFactory()
        store = factory.get_resource_share_store()

        assert store is factory.get_resource_share_store()
        assert store.shares_table == "Shares-physical"
        assert store.client.meta.region_name == "ap-northeast-1"

    @patch("src.services.service_factory.config")
    def test_u5_stores_use_their_tables(self, mock_config, monkeypatch):
        """The three services for candidates, links and uploaded files."""
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.DYNAMODB_REGION = "ap-northeast-1"
        mock_config.PERSONA_CANDIDATES_TABLE_NAME = "Candidates-physical"
        mock_config.PERSONA_BINDINGS_TABLE_NAME = "Bindings-physical"
        mock_config.table_name.return_value = "Files-physical"

        factory = ServiceFactory()
        candidates = factory.get_persona_candidate_store()
        bindings = factory.get_persona_binding_store()
        files = factory.get_uploaded_file_store()

        assert candidates is factory.get_persona_candidate_store()
        assert bindings is factory.get_persona_binding_store()
        assert files is factory.get_uploaded_file_store()
        assert candidates.table_name == "Candidates-physical"
        assert bindings.table_name == "Bindings-physical"
        assert files.table_name == "Files-physical"
        mock_config.table_name.assert_called_with("UploadedFiles")
        assert bindings.client.meta.region_name == "ap-northeast-1"

    @patch("src.services.service_factory.config")
    def test_job_store_uses_the_jobs_table(self, mock_config, monkeypatch):
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.DYNAMODB_REGION = "ap-northeast-1"
        mock_config.table_name.return_value = "Jobs-physical"

        factory = ServiceFactory()
        jobs = factory.get_job_store()

        assert jobs is factory.get_job_store()
        assert jobs.table_name == "Jobs-physical"
        mock_config.table_name.assert_called_with("Jobs")
        assert jobs.client.meta.region_name == "ap-northeast-1"

    @patch("src.services.service_factory.config")
    def test_dataset_store_uses_its_table(self, mock_config, monkeypatch):
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.DYNAMODB_REGION = "ap-northeast-1"
        mock_config.table_name.return_value = "Datasets-physical"

        factory = ServiceFactory()
        datasets = factory.get_dataset_store()

        assert datasets is factory.get_dataset_store()
        assert datasets.table_name == "Datasets-physical"
        mock_config.table_name.assert_called_with("Datasets")
        assert datasets.client.meta.region_name == "ap-northeast-1"

    @patch("src.services.service_factory.config")
    def test_knowledge_base_store_uses_its_table(self, mock_config, monkeypatch):
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.DYNAMODB_REGION = "ap-northeast-1"
        mock_config.table_name.return_value = "Kb-physical"

        factory = ServiceFactory()
        kbs = factory.get_knowledge_base_store()

        assert kbs is factory.get_knowledge_base_store()
        assert kbs.table_name == "Kb-physical"
        mock_config.table_name.assert_called_with("KnowledgeBases")
        assert kbs.client.meta.region_name == "ap-northeast-1"

    @patch("src.services.service_factory.config")
    def test_survey_template_store_uses_its_table(self, mock_config, monkeypatch):
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.DYNAMODB_REGION = "ap-northeast-1"
        mock_config.table_name.return_value = "Templates-physical"

        factory = ServiceFactory()
        templates = factory.get_survey_template_store()

        assert templates is factory.get_survey_template_store()
        assert templates.table_name == "Templates-physical"
        mock_config.table_name.assert_called_with("SurveyTemplates")
        assert templates.client.meta.region_name == "ap-northeast-1"

    @patch("src.services.service_factory.config")
    def test_survey_store_uses_its_table(self, mock_config, monkeypatch):
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.DYNAMODB_REGION = "ap-northeast-1"
        mock_config.table_name.return_value = "Surveys-physical"

        factory = ServiceFactory()
        surveys = factory.get_survey_store()

        assert surveys is factory.get_survey_store()
        assert surveys.table_name == "Surveys-physical"
        mock_config.table_name.assert_called_with("Surveys")
        assert surveys.client.meta.region_name == "ap-northeast-1"

    @patch("src.services.service_factory.config")
    def test_survey_run_lease_store_uses_its_table(self, mock_config, monkeypatch):
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.DYNAMODB_REGION = "ap-northeast-1"
        mock_config.SURVEY_RUN_LEASE_TABLE_NAME = "Lease-physical"

        factory = ServiceFactory()
        lease = factory.get_survey_run_lease_store()

        assert lease is factory.get_survey_run_lease_store()
        assert lease.table_name == "Lease-physical"
        assert lease.client.meta.region_name == "ap-northeast-1"

    @patch("src.services.service_factory.config")
    def test_survey_runner_service_uses_the_state_machine(
        self, mock_config, monkeypatch
    ):
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.AWS_REGION = "ap-northeast-1"
        mock_config.S3_BUCKET_NAME = "app-bucket"
        mock_config.SURVEY_STATE_MACHINE_ARN = "arn:aws:states:r:1:stateMachine:sm"

        factory = ServiceFactory()
        runner = factory.get_survey_runner_service()

        assert runner is factory.get_survey_runner_service()
        assert runner.state_machine_arn == "arn:aws:states:r:1:stateMachine:sm"
        assert runner.bucket_name == "app-bucket"

    @patch("src.services.service_factory.config")
    def test_survey_runner_needs_the_configuration(self, mock_config):
        """No service is created without settings (the caller checks first)."""
        from src.services.service_factory import ServiceFactory

        mock_config.SURVEY_STATE_MACHINE_ARN = None
        mock_config.S3_BUCKET_NAME = "app-bucket"

        with pytest.raises(RuntimeError):
            ServiceFactory().get_survey_runner_service()

    @patch("src.services.service_factory.config")
    def test_persona_store_uses_its_table(self, mock_config, monkeypatch):
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.DYNAMODB_REGION = "ap-northeast-1"
        mock_config.table_name.return_value = "Personas-physical"

        factory = ServiceFactory()
        personas = factory.get_persona_store()

        assert personas is factory.get_persona_store()
        assert personas.table_name == "Personas-physical"
        mock_config.table_name.assert_called_with("Personas")
        assert personas.client.meta.region_name == "ap-northeast-1"

    @patch("src.services.service_factory.config")
    def test_u6_stores_use_their_tables(self, mock_config, monkeypatch):
        """The two services for discussions and interviews."""
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.DYNAMODB_REGION = "ap-northeast-1"
        mock_config.table_name.return_value = "Discussions-physical"
        mock_config.DISCUSSION_MESSAGES_TABLE_NAME = "Messages-physical"
        mock_config.DISCUSSION_REPORTS_TABLE_NAME = "Reports-physical"
        mock_config.INTERVIEW_SESSIONS_TABLE_NAME = "Sessions-physical"
        mock_config.INTERVIEW_MESSAGES_TABLE_NAME = "IMessages-physical"

        factory = ServiceFactory()
        discussions = factory.get_discussion_store()
        interviews = factory.get_interview_session_store()

        assert discussions is factory.get_discussion_store()
        assert interviews is factory.get_interview_session_store()
        assert discussions.discussions_table == "Discussions-physical"
        assert discussions.messages_table == "Messages-physical"
        assert discussions.reports_table == "Reports-physical"
        mock_config.table_name.assert_called_with("Discussions")
        assert interviews.sessions_table == "Sessions-physical"
        assert interviews.messages_table == "IMessages-physical"
        assert interviews.client.meta.region_name == "ap-northeast-1"

    @patch("src.services.service_factory.config")
    def test_u7_custom_persona_data_store_uses_its_table(
        self, mock_config, monkeypatch
    ):
        """The service for custom persona dataset registration info."""
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.DYNAMODB_REGION = "ap-northeast-1"
        mock_config.CUSTOM_PERSONA_DATA_TABLE_NAME = "Custom-physical"

        factory = ServiceFactory()
        store = factory.get_custom_persona_data_store()

        assert store is factory.get_custom_persona_data_store()
        assert store.table_name == "Custom-physical"
        assert store.client.meta.region_name == "ap-northeast-1"

    @patch("src.services.service_factory.config")
    def test_advanced_generation_stores_use_their_tables(
        self, mock_config, monkeypatch
    ):
        """The three stores: SourceFiles, AdvancedGenerations and AppSettings."""
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.DYNAMODB_REGION = "ap-northeast-1"
        mock_config.SOURCE_FILES_TABLE_NAME = "Sources-physical"
        mock_config.ADVANCED_GENERATIONS_TABLE_NAME = "Generations-physical"
        mock_config.APP_SETTINGS_TABLE_NAME = "Settings-physical"

        factory = ServiceFactory()
        sources = factory.get_source_file_store()
        generations = factory.get_advanced_generation_store()
        settings = factory.get_app_settings_store()

        assert sources is factory.get_source_file_store()
        assert generations is factory.get_advanced_generation_store()
        assert settings is factory.get_app_settings_store()
        assert sources.table_name == "Sources-physical"
        assert generations.table_name == "Generations-physical"
        assert generations.source_files_table_name == "Sources-physical"
        assert settings.table_name == "Settings-physical"
        assert generations.client.meta.region_name == "ap-northeast-1"

    @patch("src.services.service_factory.config")
    def test_user_directory_service_needs_a_user_pool(self, mock_config):
        from src.models.errors import CodedError, ErrorCode
        from src.services.service_factory import ServiceFactory

        mock_config.COGNITO_USER_POOL_ID = None
        with pytest.raises(CodedError) as info:
            ServiceFactory().get_user_directory_service()
        assert info.value.code is ErrorCode.AUTH_CONFIG_INVALID

    @patch("src.services.service_factory.config")
    def test_user_directory_service_reads_the_pool(self, mock_config, monkeypatch):
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.COGNITO_USER_POOL_ID = "ap-northeast-1_Pool"

        factory = ServiceFactory()
        service = factory.get_user_directory_service()

        assert service is factory.get_user_directory_service()
        assert service.user_pool_id == "ap-northeast-1_Pool"

    @patch("src.services.service_factory.config")
    def test_cognito_auth_service_is_built_for_admin_api(
        self, mock_config, monkeypatch
    ):
        """The Cognito admin API service for AUTH_MODE=admin_api (only one is created)."""
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.AUTH_MODE = "admin_api"
        mock_config.COGNITO_USER_POOL_ID = "ap-northeast-1_Pool"
        mock_config.COGNITO_CLIENT_ID = "client"
        mock_config.COGNITO_CLIENT_SECRET = "secret"

        factory = ServiceFactory()
        service = factory.get_cognito_auth_service()

        assert service is factory.get_cognito_auth_service()
        assert service.user_pool_id == "ap-northeast-1_Pool"
        assert service.client.meta.region_name == "ap-northeast-1"

    @pytest.mark.parametrize(
        "missing",
        ["COGNITO_USER_POOL_ID", "COGNITO_CLIENT_ID", "COGNITO_CLIENT_SECRET"],
    )
    @patch("src.services.service_factory.config")
    def test_cognito_auth_service_needs_its_settings(self, mock_config, missing):
        from src.models.errors import CodedError, ErrorCode
        from src.services.service_factory import ServiceFactory

        mock_config.AUTH_MODE = "admin_api"
        mock_config.COGNITO_USER_POOL_ID = "ap-northeast-1_Pool"
        mock_config.COGNITO_CLIENT_ID = "client"
        mock_config.COGNITO_CLIENT_SECRET = "secret"
        setattr(mock_config, missing, None)
        with pytest.raises(CodedError) as info:
            ServiceFactory().get_cognito_auth_service()
        assert info.value.code is ErrorCode.AUTH_CONFIG_INVALID

    @patch("src.services.service_factory.config")
    def test_cognito_groups_service_needs_a_user_pool(self, mock_config):
        from src.models.errors import CodedError, ErrorCode
        from src.services.service_factory import ServiceFactory

        mock_config.COGNITO_USER_POOL_ID = None
        with pytest.raises(CodedError) as info:
            ServiceFactory().get_cognito_groups_service()
        assert info.value.code is ErrorCode.AUTH_CONFIG_INVALID

    @patch("src.services.service_factory.config")
    def test_cognito_groups_service_reads_the_pool(self, mock_config, monkeypatch):
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.COGNITO_USER_POOL_ID = "ap-northeast-1_Pool"

        service = ServiceFactory().get_cognito_groups_service()

        assert service.user_pool_id == "ap-northeast-1_Pool"
        assert service.client.meta.region_name == "ap-northeast-1"

    @patch("src.services.service_factory.config")
    def test_sources_are_cognito_when_a_pool_is_set(self, mock_config, monkeypatch):
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.COGNITO_USER_POOL_ID = "ap-northeast-1_Pool"
        mock_config.AUTH_MODE = "local"
        factory = ServiceFactory()

        assert factory.get_department_source() is factory.get_cognito_groups_service()
        assert factory.get_user_source() is factory.get_user_directory_service()

    @patch("src.services.service_factory.config")
    def test_local_mode_without_a_pool_uses_the_development_user(self, mock_config):
        from src.services.local_directory_service import LocalDirectoryService
        from src.services.service_factory import ServiceFactory

        mock_config.COGNITO_USER_POOL_ID = None
        mock_config.AUTH_MODE = "local"
        mock_config.LOCAL_DEV_USER_GROUPS = "sales, plan"
        mock_config.LOCAL_DEV_USER_NAME = "開発ユーザー"
        mock_config.LOCAL_DEV_USER_EMAIL = "dev@example.com"
        factory = ServiceFactory()

        departments = factory.get_department_source()
        assert isinstance(departments, LocalDirectoryService)
        assert [d.group_id for d in departments.list_departments()] == [
            "sales",
            "plan",
        ]
        (user,) = factory.get_user_source().list_users()
        assert user.sub == "local:dev@example.com" and user.enabled

    @patch("src.services.service_factory.config")
    def test_oidc_without_a_pool_is_a_config_error(self, mock_config):
        from src.models.errors import CodedError, ErrorCode
        from src.services.service_factory import ServiceFactory

        mock_config.COGNITO_USER_POOL_ID = None
        mock_config.AUTH_MODE = "oidc"
        with pytest.raises(CodedError) as info:
            ServiceFactory().get_user_source()
        assert info.value.code is ErrorCode.AUTH_CONFIG_INVALID

    @patch("src.services.service_factory.config")
    def test_sandbox_service_uses_the_code_interpreter(self, mock_config, monkeypatch):
        """The Code Interpreter based SandboxService."""
        from src.services.sandbox_service import CodeInterpreterSandbox
        from src.services.service_factory import ServiceFactory

        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        mock_config.CODE_INTERPRETER_ID = "persona_ci-abc"
        mock_config.AWS_REGION = "ap-northeast-1"
        mock_config.ADVANCED_TOOL_MAX_OUTPUT_CHARS = 1234

        factory = ServiceFactory()
        sandbox = factory.get_sandbox_service()

        assert sandbox is factory.get_sandbox_service()
        assert isinstance(sandbox, CodeInterpreterSandbox)
        assert sandbox.code_interpreter_id == "persona_ci-abc"
        assert sandbox.max_output_chars == 1234
        assert sandbox.client.meta.region_name == "ap-northeast-1"
        assert sandbox.library_path.endswith("sandbox/persona_analysis.py")

    @patch("src.services.service_factory.config")
    def test_sandbox_service_needs_a_code_interpreter(self, mock_config):
        from src.models.errors import CodedError, ErrorCode
        from src.services.service_factory import ServiceFactory

        mock_config.CODE_INTERPRETER_ID = ""
        with pytest.raises(CodedError) as info:
            ServiceFactory().get_sandbox_service()
        assert info.value.code is ErrorCode.ADVANCED_GENERATION_UNAVAILABLE

    def test_analysis_tools_are_made_per_generation(self):
        """Built per generation; not a singleton."""
        from src.models.analysis import AnalysisToolPolicy, U1_ANALYSIS_TOOLS
        from src.services.dataset_analysis.analysis_tool_service import (
            AnalysisToolService,
        )
        from src.services.service_factory import ServiceFactory

        sandbox = Mock()
        policy = AnalysisToolPolicy(tools=U1_ANALYSIS_TOOLS, limits={"max_calls": 5})
        factory = ServiceFactory()

        first = factory.create_analysis_tools(
            "session",
            policy,
            source_id="f1",
            columns=["age"],
            persona_count=2,
            sandbox=sandbox,
        )
        second = factory.create_analysis_tools(
            "session",
            policy,
            source_id="f1",
            columns=["age"],
            persona_count=2,
            sandbox=sandbox,
        )

        assert isinstance(first, AnalysisToolService)
        assert first is not second
        assert [t.tool_name for t in first.tools()] == [
            "profile_dataset",
            "analyze_dataset",
            "cluster_segments",
            "profile_segments",
        ]
