"""Unit tests for the Survey models (Survey, TemplateImage, PersonaStatistics, VisualAnalysisData, InsightReport)."""

from datetime import datetime
from decimal import Decimal

import json

import pytest

from src.models.survey import (
    RUN_QUEUE_ACTIVE,
    Survey,
    InsightReport,
    SurveyStatus,
    TemplateSnapshot,
    VisualAnalysisData,
    PersonaStatistics,
)
from src.models.survey_run import SurveyRunItem, SurveyRunOutcome
from src.models.survey_template import Question, SurveyTemplate, TemplateImage


class TestTemplateImage:
    def test_create_new(self):
        img = TemplateImage.create_new(
            "商品画像", "survey_images/test.png", "image/png", "test.png"
        )
        assert img.name == "商品画像"
        assert img.file_path == "survey_images/test.png"
        assert img.mime_type == "image/png"
        assert img.original_filename == "test.png"
        assert img.id

    def test_to_dict_from_dict_roundtrip(self):
        img = TemplateImage.create_new("img", "path/img.jpg", "image/jpeg", "orig.jpg")
        data = img.to_dict()
        restored = TemplateImage.from_dict(data)
        assert restored.id == img.id
        assert restored.name == img.name
        assert restored.file_path == img.file_path
        assert restored.mime_type == img.mime_type
        assert restored.original_filename == img.original_filename


class TestInsightReport:
    def test_create_new(self):
        report = InsightReport.create_new("survey-1", "レポート内容")
        assert report.survey_id == "survey-1"
        assert report.content == "レポート内容"
        assert report.id
        assert isinstance(report.created_at, datetime)

    def test_to_dict_from_dict_roundtrip(self):
        report = InsightReport.create_new("s1", "content")
        data = report.to_dict()
        restored = InsightReport.from_dict(data)
        assert restored.id == report.id
        assert restored.survey_id == report.survey_id
        assert restored.content == report.content
        assert restored.created_at == report.created_at


class TestVisualAnalysisData:
    def test_default_empty(self):
        data = VisualAnalysisData()
        assert data.multiple_choice_charts == []
        assert data.scale_rating_charts == []

    def test_with_data(self):
        charts = [{"question": "Q1", "data": [1, 2, 3]}]
        data = VisualAnalysisData(multiple_choice_charts=charts)
        assert len(data.multiple_choice_charts) == 1


class TestPersonaStatistics:
    def test_creation(self):
        stats = PersonaStatistics(
            total_count=100,
            sex_distribution={"男性": 50, "女性": 50},
            age_distribution={"20代": 30, "30代": 70},
            occupation_distribution={"会社員": 80, "自営業": 20},
            region_distribution={"関東": 60, "関西": 40},
            prefecture_distribution={"東京都": 40, "大阪府": 30, "その他": 30},
            marital_status_distribution={"既婚": 50, "未婚": 50},
            age_stats={"min": 20, "max": 59, "average": 35.5},
        )
        assert stats.total_count == 100
        assert stats.sex_distribution["男性"] == 50
        assert stats.age_stats["average"] == 35.5


class TestSurvey:
    def test_create_new_with_datasource(self):
        survey = Survey.create_new(
            name="テスト",
            description="説明",
            template_id="tmpl-1",
            persona_count=200,
            datasource="custom_segment",
        )
        assert survey.datasource == "custom_segment"
        assert survey.status == "queued"

    def test_create_new_without_datasource(self):
        survey = Survey.create_new(
            name="テスト",
            description="",
            template_id="tmpl-1",
            persona_count=100,
        )
        assert survey.datasource is None

    def test_to_dict_includes_datasource(self):
        survey = Survey.create_new(
            name="テスト",
            description="",
            template_id="tmpl-1",
            persona_count=100,
            datasource="nemotron",
        )
        data = survey.to_dict()
        assert data["datasource"] == "nemotron"

    def test_to_dict_excludes_none_datasource(self):
        survey = Survey.create_new(
            name="テスト",
            description="",
            template_id="tmpl-1",
            persona_count=100,
        )
        data = survey.to_dict()
        assert "datasource" not in data

    def test_from_dict_with_datasource(self):
        survey = Survey.create_new(
            name="テスト",
            description="",
            template_id="tmpl-1",
            persona_count=100,
            datasource="my_data",
        )
        data = survey.to_dict()
        restored = Survey.from_dict(data)
        assert restored.datasource == "my_data"

    def test_from_dict_without_datasource_field(self):
        """Backward compatibility with existing data (no datasource field)."""
        data = {
            "id": "test-id",
            "name": "テスト",
            "description": "",
            "template_id": "tmpl-1",
            "persona_count": 100,
            "filters": None,
            "status": "completed",
            "s3_result_path": None,
            "insight_report": None,
            "created_at": "2025-01-01T00:00:00",
            "updated_at": "2025-01-01T00:00:00",
            "error_message": None,
        }
        restored = Survey.from_dict(data)
        assert restored.datasource is None


# =============================================================================
# Owner, shared targets and template copy
# =============================================================================


def _legacy_template_dict() -> dict:
    """A template written before v1.0.0 (no owner, no shares)."""
    return {
        "id": "tmpl-old",
        "name": "古いテンプレート",
        "questions": [
            {
                "id": "q1",
                "text": "好きな色は？",
                "question_type": "free_text",
                "options": [],
                "scale_min": 1,
                "scale_max": 5,
            }
        ],
        "created_at": "2025-01-01T00:00:00",
        "updated_at": "2025-01-01T00:00:00",
    }


class TestSurveyTemplateOwnership:
    def test_create_new_has_no_owner_and_no_shares(self):
        template = SurveyTemplate.create_new(
            name="t", questions=[Question.create_free_text("Q")]
        )
        assert template.owner_sub is None
        assert template.shared_group_ids == frozenset()

    def test_owned_by_returns_a_new_instance(self):
        template = SurveyTemplate.create_new(
            name="t", questions=[Question.create_free_text("Q")]
        )
        owned = template.owned_by("user-a")
        assert owned.owner_sub == "user-a"
        assert template.owner_sub is None
        assert owned.id == template.id

    def test_to_dict_omits_missing_owner_and_empty_shares(self):
        template = SurveyTemplate.create_new(
            name="t", questions=[Question.create_free_text("Q")]
        )
        data = template.to_dict()
        assert "owner_sub" not in data
        assert "shared_group_ids" not in data

    def test_to_dict_and_from_dict_keep_owner_and_shares(self):
        data = {
            **_legacy_template_dict(),
            "owner_sub": "user-a",
            "shared_group_ids": {"sales", "plan"},
        }
        template = SurveyTemplate.from_dict(data)
        assert template.owner_sub == "user-a"
        assert template.shared_group_ids == frozenset({"sales", "plan"})
        out = template.to_dict()
        assert out["owner_sub"] == "user-a"
        assert out["shared_group_ids"] == ["plan", "sales"]

    def test_from_dict_reads_a_template_without_owner(self):
        template = SurveyTemplate.from_dict(_legacy_template_dict())
        assert template.owner_sub is None
        assert template.shared_group_ids == frozenset()

    def test_edited_keeps_owner_shares_and_created_at(self):
        template = SurveyTemplate.from_dict(
            {
                **_legacy_template_dict(),
                "owner_sub": "user-a",
                "shared_group_ids": ["sales"],
            }
        )
        edited = template.edited(
            name="新しい名前",
            questions=[Question.create_free_text("Q2")],
            images=[],
            context="",
        )
        assert edited.name == "新しい名前"
        assert edited.owner_sub == "user-a"
        assert edited.shared_group_ids == frozenset({"sales"})
        assert edited.created_at == template.created_at
        assert edited.updated_at >= template.updated_at


class TestTemplateContext:
    """The premise shared by all questions (empty means there is none)."""

    def _template(self, context: str = "") -> SurveyTemplate:
        return SurveyTemplate.create_new(
            name="t", questions=[Question.create_free_text("Q")], context=context
        )

    def test_roundtrip_keeps_the_context(self):
        template = self._template("微糖の缶コーヒー\n朝の通勤中")
        restored = SurveyTemplate.from_dict(template.to_dict())
        assert restored.context == "微糖の缶コーヒー\n朝の通勤中"

    def test_an_empty_context_is_not_stored(self):
        assert "context" not in self._template().to_dict()

    def test_a_template_saved_without_the_field_reads_as_empty(self):
        template = SurveyTemplate.from_dict(_legacy_template_dict())
        assert template.context == ""

    @pytest.mark.parametrize("new_context", ["新しい前提", ""])
    def test_edited_replaces_the_context(self, new_context):
        template = self._template("元の前提")
        edited = template.edited(
            name="t", questions=template.questions, images=[], context=new_context
        )
        assert edited.context == new_context
        assert template.context == "元の前提"

    def test_editing_without_saying_what_the_context_is_is_refused(self):
        """Leaving it out must not drop the stored premise unnoticed."""
        template = self._template("元の前提")
        with pytest.raises(TypeError):
            template.edited(name="t", questions=template.questions, images=[])


class TestTemplateSnapshot:
    def test_from_template_copies_name_questions_and_image_refs(self):
        image = TemplateImage.create_new(
            "商品", "s3://b/uploads/u/survey_image/x_a.png", "image/png", "a.png"
        )
        template = SurveyTemplate.create_new(
            name="t", questions=[Question.create_free_text("Q")], images=[image]
        )
        snapshot = TemplateSnapshot.from_template(template)
        assert snapshot.name == "t"
        assert [q.text for q in snapshot.questions] == ["Q"]
        assert snapshot.images[0].id == image.id
        assert snapshot.image(image.id) == image
        assert snapshot.image("other") is None

    def test_roundtrip(self):
        template = SurveyTemplate.create_new(
            name="t", questions=[Question.create_scale_rating("満足度")]
        )
        snapshot = TemplateSnapshot.from_template(template)
        restored = TemplateSnapshot.from_dict(snapshot.to_dict())
        assert restored == snapshot

    def test_to_dict_omits_empty_images(self):
        template = SurveyTemplate.create_new(
            name="t", questions=[Question.create_free_text("Q")]
        )
        assert "images" not in TemplateSnapshot.from_template(template).to_dict()

    def test_copies_and_restores_the_context(self):
        template = SurveyTemplate.create_new(
            name="t",
            questions=[Question.create_free_text("Q")],
            context="微糖の缶コーヒー",
        )
        snapshot = TemplateSnapshot.from_template(template)
        assert snapshot.context == "微糖の缶コーヒー"
        assert TemplateSnapshot.from_dict(snapshot.to_dict()) == snapshot

    def test_a_snapshot_saved_without_the_context_reads_as_empty(self):
        template = SurveyTemplate.create_new(
            name="t", questions=[Question.create_free_text("Q")]
        )
        data = TemplateSnapshot.from_template(template).to_dict()
        assert "context" not in data
        assert TemplateSnapshot.from_dict(data).context == ""

    def test_from_dict_converts_decimal_scale_values(self):
        from decimal import Decimal

        data = {
            "name": "t",
            "questions": [
                {
                    "id": "q1",
                    "text": "Q",
                    "question_type": "scale_rating",
                    "options": [],
                    "scale_min": Decimal("1"),
                    "scale_max": Decimal("7"),
                }
            ],
        }
        snapshot = TemplateSnapshot.from_dict(data)
        assert snapshot.questions[0].scale_max == 7


class TestSurveyOwnershipAndSnapshot:
    def _survey(self, **kwargs: object) -> Survey:
        template = SurveyTemplate.create_new(
            name="テンプレ", questions=[Question.create_free_text("Q")]
        )
        return Survey.create_new(
            name="s",
            description="",
            template_id=template.id,
            persona_count=100,
            datasource="nemotron",
            owner_sub="user-a",
            template_snapshot=TemplateSnapshot.from_template(template),
            **kwargs,
        )

    def test_create_new_records_owner_snapshot_and_no_shares(self):
        survey = self._survey(datasource_name=None)
        assert survey.owner_sub == "user-a"
        assert survey.shared_group_ids == frozenset()
        assert survey.template_snapshot is not None
        assert survey.template_snapshot.name == "テンプレ"

    def test_to_dict_from_dict_keeps_snapshot_and_datasource_name(self):
        survey = self._survey(datasource_name="顧客データ")
        data = survey.to_dict()
        assert data["owner_sub"] == "user-a"
        assert data["datasource_name"] == "顧客データ"
        assert data["template_snapshot"]["name"] == "テンプレ"
        assert "shared_group_ids" not in data
        restored = Survey.from_dict({**data, "shared_group_ids": {"sales"}})
        assert restored.owner_sub == "user-a"
        assert restored.datasource_name == "顧客データ"
        assert restored.template_snapshot == survey.template_snapshot
        assert restored.shared_group_ids == frozenset({"sales"})

    def test_to_dict_omits_missing_owner_snapshot_and_datasource_name(self):
        survey = Survey.create_new(
            name="s", description="", template_id="t", persona_count=100
        )
        data = survey.to_dict()
        for key in (
            "owner_sub",
            "template_snapshot",
            "datasource_name",
            "shared_group_ids",
        ):
            assert key not in data

    def test_from_dict_reads_a_survey_before_v1(self):
        data = {
            "id": "old",
            "name": "古い",
            "description": "",
            "template_id": "t",
            "persona_count": 100,
            "status": "completed",
            "created_at": "2025-01-01T00:00:00",
            "updated_at": "2025-01-01T00:00:00",
        }
        survey = Survey.from_dict(data)
        assert survey.owner_sub is None
        assert survey.template_snapshot is None
        assert survey.shared_group_ids == frozenset()

    def test_template_name_prefers_the_snapshot(self):
        assert self._survey().template_name == "テンプレ"
        legacy = Survey.create_new(
            name="s", description="", template_id="t", persona_count=100
        )
        assert legacy.template_name is None


# =============================================================================
# Migration to on-demand inference
# =============================================================================


def _base_record(**extra: object) -> dict:
    """A survey record as DynamoDB holds it (strings for timestamps)."""
    return {
        "id": "s-1",
        "name": "s",
        "description": "",
        "template_id": "t",
        "persona_count": 100,
        "status": "completed",
        "created_at": "2026-10-01T00:00:00",
        "updated_at": "2026-10-01T00:00:00",
        **extra,
    }


class TestSurveyQueue:
    """A new survey waits in the queue."""

    def test_create_new_is_queued_with_run_queue_and_queued_at(self):
        survey = Survey.create_new(
            name="s", description="", template_id="t", persona_count=10
        )
        assert survey.status == SurveyStatus.QUEUED
        assert survey.run_queue == RUN_QUEUE_ACTIVE
        assert survey.queued_at is not None
        assert survey.queued_at.tzinfo is not None
        data = survey.to_dict()
        assert data["status"] == "queued"
        assert data["run_queue"] == "active"
        assert data["queued_at"] == survey.queued_at.isoformat()

    def test_create_new_has_no_execution_fields(self):
        data = Survey.create_new(
            name="s", description="", template_id="t", persona_count=10
        ).to_dict()
        for key in (
            "execution_arn",
            "started_at",
            "start_attempts",
            "finish_attempts",
            "model_id",
            "failed_count",
            "start_blocked_since",
        ):
            assert key not in data

    def test_status_values(self):
        assert [s.value for s in SurveyStatus] == [
            "queued",
            "running",
            "completed",
            "error",
            "pending",
        ]


class TestSurveyExecutionFields:
    """The new fields round-trip; None and zero counts are not written."""

    def test_roundtrip_of_every_new_field(self):
        data = _base_record(
            status="running",
            run_queue="active",
            queued_at="2026-10-30T01:00:00+00:00",
            execution_arn="arn:aws:states:ap-northeast-1:1:execution:sm:s-1",
            started_at="2026-10-30T01:00:05+00:00",
            start_attempts=Decimal("2"),
            finish_attempts=Decimal("1"),
            model_id="global.anthropic.claude-haiku-5-5",
            failed_count=Decimal("3"),
            start_blocked_since="2026-10-30T01:00:01+00:00",
        )
        survey = Survey.from_dict(data)
        assert survey.run_queue == "active"
        assert survey.queued_at == datetime.fromisoformat("2026-10-30T01:00:00+00:00")
        assert survey.execution_arn.endswith(":s-1")
        assert survey.started_at == datetime.fromisoformat("2026-10-30T01:00:05+00:00")
        assert survey.start_attempts == 2
        assert survey.finish_attempts == 1
        assert survey.model_id == "global.anthropic.claude-haiku-5-5"
        assert survey.failed_count == 3
        assert survey.start_blocked_since is not None
        out = survey.to_dict()
        assert out["queued_at"] == "2026-10-30T01:00:00+00:00"
        assert out["started_at"] == "2026-10-30T01:00:05+00:00"
        assert out["start_attempts"] == 2
        assert out["finish_attempts"] == 1
        assert out["failed_count"] == 3
        assert out["execution_arn"] == data["execution_arn"]

    def test_completed_record_before_the_switch_reads_as_before(self):
        survey = Survey.from_dict(_base_record(s3_result_path="s3://b/k.csv"))
        assert survey.run_queue is None
        assert survey.execution_arn is None
        assert survey.start_attempts == 0
        assert survey.finish_attempts == 0
        assert survey.failed_count is None
        out = survey.to_dict()
        for key in ("run_queue", "queued_at", "execution_arn", "failed_count"):
            assert key not in out

    def test_zero_failed_count_is_kept(self):
        """failed_count=0 is a fact (all answered), unlike a missing count."""
        survey = Survey.from_dict(_base_record(failed_count=0))
        assert survey.failed_count == 0
        assert survey.to_dict()["failed_count"] == 0


class TestLegacyInFlight:
    """running / pending without an execution and a queue entry."""

    @pytest.mark.parametrize("status", ["running", "pending"])
    def test_old_running_and_pending_are_interrupted(self, status):
        assert Survey.from_dict(_base_record(status=status)).is_legacy_in_flight

    def test_new_queued_is_not(self):
        survey = Survey.create_new(
            name="s", description="", template_id="t", persona_count=10
        )
        assert not survey.is_legacy_in_flight

    def test_new_running_with_execution_is_not(self):
        survey = Survey.from_dict(
            _base_record(status="running", run_queue="active", execution_arn="arn:x")
        )
        assert not survey.is_legacy_in_flight

    @pytest.mark.parametrize("status", ["completed", "error"])
    def test_finished_surveys_are_not(self, status):
        assert not Survey.from_dict(_base_record(status=status)).is_legacy_in_flight


class TestSurveyRunItem:
    """One line of the Distributed Map input (entities.md SurveyRunItem)."""

    def test_body_item_embeds_the_encoded_body_as_is(self):
        """The body is JSON-encoded once and embedded in the line as-is (no double conversion)."""
        item = SurveyRunItem(record_id="p1", model_id="m", body_json='{"a": "あ"}')
        line = item.to_json_line()
        assert json.loads(line) == {
            "record_id": "p1",
            "model_id": "m",
            "body": {"a": "あ"},
        }
        assert line.endswith('"body": {"a": "あ"}}')

    def test_s3_item(self):
        item = SurveyRunItem(record_id="p1", model_id="m", body_s3_uri="s3://b/k")
        assert json.loads(item.to_json_line()) == {
            "record_id": "p1",
            "model_id": "m",
            "body_s3_uri": "s3://b/k",
        }

    def test_the_line_is_one_line(self):
        item = SurveyRunItem(record_id="p\n1", model_id="m", body_json='{"a": "x\\ny"}')
        assert "\n" not in item.to_json_line()

    @pytest.mark.parametrize("body_json", ['{"a":\n1}', '{"a":\r\n1}'])
    def test_a_body_over_several_lines_is_refused(self, body_json):
        """A multi-line body would split the JSONL line, so it is rejected."""
        with pytest.raises(ValueError):
            SurveyRunItem(record_id="p1", model_id="m", body_json=body_json)

    @pytest.mark.parametrize(
        "kwargs", [{}, {"body_json": "{}", "body_s3_uri": "s3://b/k"}]
    )
    def test_exactly_one_of_body_and_uri(self, kwargs):
        with pytest.raises(ValueError):
            SurveyRunItem(record_id="p1", model_id="m", **kwargs)


class TestSurveyRunOutcome:
    """The summary built from the execution's results (not stored)."""

    def test_failed_count_is_the_distinct_failed_ids(self):
        outcome = SurveyRunOutcome(
            execution_status="SUCCEEDED",
            answers={"p1": {"q1": "A"}},
            failed_record_ids=frozenset({"p2", "p3"}),
            total=3,
        )
        assert outcome.failed_count == 2
        assert outcome.answers["p1"]["q1"] == "A"

    def test_total_must_be_positive(self):
        with pytest.raises(ValueError):
            SurveyRunOutcome(
                execution_status="SUCCEEDED",
                answers={},
                failed_record_ids=frozenset(),
                total=0,
            )
