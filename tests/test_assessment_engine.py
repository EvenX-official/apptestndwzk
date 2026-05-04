"""Unit tests for the assessment scoring engine."""
import uuid
from dataclasses import dataclass, field
from typing import Any, List, Optional

import pytest

from app.services.assessment_engine import AssessmentEngine, AssessmentEngineError
from app.schemas.assessment import QuestionResponse


# ── Minimal ORM-like stubs ────────────────────────────────────────────────────

@dataclass
class StubOption:
    value: int
    label: str

    def __getitem__(self, key):
        return getattr(self, key)


@dataclass
class StubQuestion:
    id: uuid.UUID
    order_index: int
    text: str
    response_type: str
    weight: int = 1
    is_required: bool = True
    subscale: Optional[str] = None
    options: Optional[List[dict]] = None


@dataclass
class StubRule:
    min_score: int
    max_score: int
    severity_band: str
    fit_for_duty: bool
    description: Optional[str] = None


@dataclass
class StubAssessment:
    id: uuid.UUID = field(default_factory=uuid.uuid4)
    code: str = "TEST"
    questions: List[StubQuestion] = field(default_factory=list)
    scoring_rules: List[StubRule] = field(default_factory=list)


# ── Helpers ───────────────────────────────────────────────────────────────────

LIKERT_OPTIONS = [
    {"value": 0, "label": "Not at all"},
    {"value": 1, "label": "A little"},
    {"value": 2, "label": "Moderately"},
    {"value": 3, "label": "Quite a bit"},
    {"value": 4, "label": "Extremely"},
]


def make_pcl5_stub() -> StubAssessment:
    questions = [
        StubQuestion(
            id=uuid.uuid4(),
            order_index=i + 1,
            text=f"Question {i+1}",
            response_type="likert",
            options=LIKERT_OPTIONS,
            subscale="intrusion" if i < 5 else "avoidance",
        )
        for i in range(20)
    ]
    rules = [
        StubRule(0,  20, "normal",   True),
        StubRule(21, 32, "mild",     True),
        StubRule(33, 44, "moderate", False),
        StubRule(45, 59, "severe",   False),
        StubRule(60, 80, "extreme",  False),
    ]
    return StubAssessment(code="PCL-5", questions=questions, scoring_rules=rules)


def all_value_responses(assessment: StubAssessment, value: int) -> List[QuestionResponse]:
    return [QuestionResponse(question_id=q.id, value=value) for q in assessment.questions]


# ── Tests ─────────────────────────────────────────────────────────────────────

engine = AssessmentEngine()


def test_score_all_zeros_is_normal():
    assessment = make_pcl5_stub()
    responses = all_value_responses(assessment, 0)
    result = engine.score(assessment, responses)
    assert result.total_score == 0
    assert result.severity_band == "normal"
    assert result.fit_for_duty is True


def test_score_all_fours_is_extreme():
    assessment = make_pcl5_stub()
    responses = all_value_responses(assessment, 4)
    result = engine.score(assessment, responses)
    assert result.total_score == 80
    assert result.severity_band == "extreme"
    assert result.fit_for_duty is False


def test_moderate_threshold():
    assessment = make_pcl5_stub()
    # Need score of 33 — assign 1 to each of 20 questions = 20, then boost 13 more
    responses = all_value_responses(assessment, 1)  # total = 20
    # Override first question to value 14 → total = 20 - 1 + 14 = 33... wait max is 4
    # Use value=2 for first 13 questions and value=1 for rest: 13*2 + 7*1 = 26+7 = 33
    for i in range(13):
        responses[i] = QuestionResponse(question_id=assessment.questions[i].id, value=2)
    result = engine.score(assessment, responses)
    assert result.total_score == 33
    assert result.severity_band == "moderate"
    assert result.fit_for_duty is False


def test_missing_required_question_raises():
    assessment = make_pcl5_stub()
    responses = all_value_responses(assessment, 0)[:-1]  # drop last
    with pytest.raises(AssessmentEngineError, match="Missing required questions"):
        engine.score(assessment, responses)


def test_invalid_likert_value_raises():
    assessment = make_pcl5_stub()
    responses = all_value_responses(assessment, 0)
    responses[0] = QuestionResponse(question_id=assessment.questions[0].id, value=99)
    with pytest.raises(AssessmentEngineError, match="Invalid value"):
        engine.score(assessment, responses)


def test_yes_no_scoring():
    q_id = uuid.uuid4()
    question = StubQuestion(id=q_id, order_index=1, text="Test", response_type="yes_no")
    rule = StubRule(0, 1, "normal", True)
    assessment = StubAssessment(questions=[question], scoring_rules=[rule])

    for val in (0, 1, True, False):
        resp = [QuestionResponse(question_id=q_id, value=val)]
        result = engine.score(assessment, resp)
        assert result.total_score == int(bool(val))


def test_free_text_does_not_contribute_to_score():
    q_id = uuid.uuid4()
    question = StubQuestion(id=q_id, order_index=1, text="Describe...", response_type="free_text", is_required=False)
    rule = StubRule(0, 0, "normal", True)
    assessment = StubAssessment(questions=[question], scoring_rules=[rule])
    resp = [QuestionResponse(question_id=q_id, value="long narrative text")]
    result = engine.score(assessment, resp)
    assert result.total_score == 0


def test_subscale_grouping():
    a = make_pcl5_stub()
    responses = all_value_responses(a, 2)
    result = engine.score(a, responses)
    subscale_names = {s.subscale for s in result.subscale_scores}
    assert "intrusion" in subscale_names
    assert "avoidance" in subscale_names


def test_duplicate_responses_raises():
    from pydantic import ValidationError
    from app.schemas.assessment import AssessmentSubmission
    q_id = uuid.uuid4()
    with pytest.raises(ValidationError):
        AssessmentSubmission(
            assessment_id=uuid.uuid4(),
            responses=[
                QuestionResponse(question_id=q_id, value=1),
                QuestionResponse(question_id=q_id, value=2),
            ],
        )
