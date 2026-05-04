"""
Survey & Assessment Scoring Engine.

Supports:
  - PCL-5        (PTSD Checklist for DSM-5, 0–80)
  - PHQ-9        (Patient Health Questionnaire, 0–27)
  - GAD-7        (Generalized Anxiety Disorder, 0–21)
  - Post-Incident Debriefing (custom composite)

Scoring is driven by the ScoringRule table, making this engine instrument-agnostic.
The only hard-coded knowledge here is response-type handling.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.assessment import Assessment, Question, ScoringRule
from app.models.patient import AssessmentResult, PatientRecord
from app.schemas.assessment import AssessmentSubmission, QuestionResponse, SubscaleScore
from app.core.encryption import encrypt_json, encrypt_field, decrypt_json


@dataclass
class ScoreBreakdown:
    total_score: int
    max_possible: int
    severity_band: str
    fit_for_duty: bool
    subscale_scores: List[SubscaleScore] = field(default_factory=list)
    scoring_rule_description: Optional[str] = None


class AssessmentEngineError(Exception):
    pass


class AssessmentEngine:
    """
    Stateless scoring engine.  Pass it the Assessment ORM object and a
    list of validated QuestionResponse objects; it returns a ScoreBreakdown.
    """

    def score(
        self,
        assessment: Assessment,
        responses: List[QuestionResponse],
    ) -> ScoreBreakdown:
        questions_by_id: Dict[uuid.UUID, Question] = {q.id: q for q in assessment.questions}

        # Validate all required questions are answered
        required_ids = {q.id for q in assessment.questions if q.is_required}
        answered_ids = {r.question_id for r in responses}
        missing = required_ids - answered_ids
        if missing:
            raise AssessmentEngineError(
                f"Missing required questions: {[str(i) for i in missing]}"
            )

        # Compute per-question scores grouped by subscale
        subscale_totals: Dict[str, int] = {}
        subscale_max: Dict[str, int] = {}
        total_score = 0
        max_possible = 0

        for resp in responses:
            question = questions_by_id.get(resp.question_id)
            if question is None:
                raise AssessmentEngineError(f"Unknown question id: {resp.question_id}")

            q_score, q_max = self._score_response(question, resp.value)
            weighted_score = q_score * question.weight
            weighted_max = q_max * question.weight

            total_score += weighted_score
            max_possible += weighted_max

            sub = question.subscale or "_total"
            subscale_totals[sub] = subscale_totals.get(sub, 0) + weighted_score
            subscale_max[sub] = subscale_max.get(sub, 0) + weighted_max

        # Determine severity band from scoring rules
        rule = self._apply_rules(assessment.scoring_rules, total_score)
        if rule is None:
            raise AssessmentEngineError(
                f"No scoring rule matches total_score={total_score} "
                f"for assessment '{assessment.code}'"
            )

        subscale_scores = [
            SubscaleScore(
                subscale=sub,
                score=subscale_totals[sub],
                max_possible=subscale_max[sub],
            )
            for sub in subscale_totals
            if sub != "_total"
        ]

        return ScoreBreakdown(
            total_score=total_score,
            max_possible=max_possible,
            severity_band=rule.severity_band,
            fit_for_duty=rule.fit_for_duty,
            subscale_scores=subscale_scores,
            scoring_rule_description=rule.description,
        )

    # ── Private helpers ───────────────────────────────────────────────────────

    def _score_response(self, question: Question, value: Any) -> Tuple[int, int]:
        """Returns (achieved_score, max_possible_score) for one response."""
        rt = question.response_type

        if rt == "likert":
            options = question.options or []
            valid_values = {opt["value"] for opt in options}
            if value not in valid_values:
                raise AssessmentEngineError(
                    f"Invalid value '{value}' for Likert question {question.id}. "
                    f"Valid: {sorted(valid_values)}"
                )
            max_v = max(opt["value"] for opt in options) if options else 0
            return int(value), max_v

        if rt == "yes_no":
            if value not in (0, 1, True, False):
                raise AssessmentEngineError(f"yes_no response must be 0 or 1, got {value!r}")
            return int(bool(value)), 1

        if rt == "free_text":
            # Free text does not contribute to numeric scoring
            return 0, 0

        if rt == "multi_select":
            if not isinstance(value, list):
                raise AssessmentEngineError("multi_select response must be a list")
            options = question.options or []
            valid_values = {opt["value"] for opt in options}
            invalid = set(value) - valid_values
            if invalid:
                raise AssessmentEngineError(f"Invalid multi_select values: {invalid}")
            selected_score = sum(
                opt["value"] for opt in options if opt["value"] in value
            )
            max_v = sum(opt["value"] for opt in options if opt["value"] > 0)
            return selected_score, max_v

        raise AssessmentEngineError(f"Unknown response_type: {rt}")

    def _apply_rules(
        self, rules: List[ScoringRule], total_score: int
    ) -> Optional[ScoringRule]:
        for rule in sorted(rules, key=lambda r: r.min_score):
            if rule.min_score <= total_score <= rule.max_score:
                return rule
        return None


# ── Service layer wrapper (async, database-aware) ─────────────────────────────

class AssessmentService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self._engine = AssessmentEngine()

    async def get_assessment(self, assessment_id: uuid.UUID) -> Assessment:
        stmt = (
            select(Assessment)
            .where(Assessment.id == assessment_id, Assessment.is_active.is_(True))
        )
        result = await self.db.execute(stmt)
        assessment = result.scalar_one_or_none()
        if assessment is None:
            raise AssessmentEngineError(f"Assessment {assessment_id} not found or inactive")
        # Eagerly load questions and rules (already joined via relationship lazy="select")
        await self.db.refresh(assessment, ["questions", "scoring_rules"])
        return assessment

    async def submit_assessment(
        self,
        submission: AssessmentSubmission,
        patient_record: PatientRecord,
        clinician_id: Optional[uuid.UUID] = None,
    ) -> AssessmentResult:
        assessment = await self.get_assessment(submission.assessment_id)
        breakdown = self._engine.score(assessment, submission.responses)

        # Build encrypted payloads
        raw_responses_dict = {
            str(r.question_id): r.value for r in submission.responses
        }
        scores_dict = {
            "total": breakdown.total_score,
            "max_possible": breakdown.max_possible,
            "subscales": [
                {"subscale": s.subscale, "score": s.score, "max_possible": s.max_possible}
                for s in breakdown.subscale_scores
            ],
        }

        result = AssessmentResult(
            patient_record_id=patient_record.id,
            assessment_id=assessment.id,
            administered_by=clinician_id,
            raw_responses_enc=encrypt_json(raw_responses_dict),
            scores_enc=encrypt_json(scores_dict),
            total_score=breakdown.total_score,
            severity_band=breakdown.severity_band,
            fit_for_duty=breakdown.fit_for_duty,
            notes_enc=encrypt_field(submission.notes) if submission.notes else None,
            incident_date=submission.incident_date,
            completed_at=datetime.now(tz=timezone.utc),
        )
        self.db.add(result)
        await self.db.flush()
        await self.db.refresh(result)
        return result

    async def get_result(
        self, result_id: uuid.UUID, decrypt: bool = False
    ) -> dict:
        stmt = select(AssessmentResult).where(AssessmentResult.id == result_id)
        row = await self.db.execute(stmt)
        result = row.scalar_one_or_none()
        if result is None:
            raise AssessmentEngineError(f"Result {result_id} not found")

        out = {
            "id": result.id,
            "assessment_id": result.assessment_id,
            "total_score": result.total_score,
            "severity_band": result.severity_band,
            "fit_for_duty": result.fit_for_duty,
            "completed_at": result.completed_at,
            "incident_date": result.incident_date,
        }

        if decrypt:
            out["raw_responses"] = decrypt_json(result.raw_responses_enc)
            out["scores"] = decrypt_json(result.scores_enc)
            if result.notes_enc:
                from app.core.encryption import decrypt_field
                out["notes"] = decrypt_field(result.notes_enc)

        return out


# ── Built-in instrument seed data ─────────────────────────────────────────────

PCL5_SEED = {
    "name": "PTSD Checklist for DSM-5",
    "code": "PCL-5",
    "category": "ptsd",
    "version": "1.0",
    "description": (
        "20-item self-report measure assessing DSM-5 PTSD symptoms. "
        "Total score range: 0–80. Provisional PTSD threshold ≥ 33."
    ),
    "instructions": (
        "Below is a list of problems that people sometimes have in response to a very "
        "stressful experience. Please read each problem carefully and then circle one "
        "of the numbers to the right to indicate how much you have been bothered by that "
        "problem in the past month."
    ),
    "questions": [
        {"order_index": i + 1, "text": text, "subscale": sub, "response_type": "likert",
         "options": [
             {"value": 0, "label": "Not at all"},
             {"value": 1, "label": "A little bit"},
             {"value": 2, "label": "Moderately"},
             {"value": 3, "label": "Quite a bit"},
             {"value": 4, "label": "Extremely"},
         ], "weight": 1, "is_required": True}
        for i, (text, sub) in enumerate([
            ("Repeated, disturbing, and unwanted memories of the stressful experience", "intrusion"),
            ("Repeated, disturbing dreams of the stressful experience", "intrusion"),
            ("Suddenly feeling or acting as if the stressful experience were actually happening again", "intrusion"),
            ("Feeling very upset when something reminded you of the stressful experience", "intrusion"),
            ("Having strong physical reactions when something reminded you of the experience", "intrusion"),
            ("Avoiding internal reminders of the stressful experience", "avoidance"),
            ("Avoiding external reminders of the stressful experience", "avoidance"),
            ("Trouble remembering important parts of the stressful experience", "cognition"),
            ("Having strong negative beliefs about yourself, other people, or the world", "cognition"),
            ("Blaming yourself or someone else for the stressful experience", "cognition"),
            ("Having strong negative feelings such as fear, horror, anger, guilt, or shame", "cognition"),
            ("Loss of interest in activities that you used to enjoy", "cognition"),
            ("Feeling distant or cut off from other people", "cognition"),
            ("Trouble experiencing positive feelings", "cognition"),
            ("Irritable behavior, angry outbursts, or acting aggressively", "arousal"),
            ("Taking too many risks or doing things that could cause you harm", "arousal"),
            ("Being 'superalert' or watchful or on guard", "arousal"),
            ("Feeling jumpy or easily startled", "arousal"),
            ("Having difficulty concentrating", "arousal"),
            ("Trouble falling or staying asleep", "arousal"),
        ])
    ],
    "scoring_rules": [
        {"min_score": 0,  "max_score": 20, "severity_band": "normal",   "fit_for_duty": True,  "description": "No significant PTSD symptoms"},
        {"min_score": 21, "max_score": 32, "severity_band": "mild",     "fit_for_duty": True,  "description": "Mild symptoms; monitor and support"},
        {"min_score": 33, "max_score": 44, "severity_band": "moderate", "fit_for_duty": False, "description": "Probable PTSD; clinical evaluation required"},
        {"min_score": 45, "max_score": 59, "severity_band": "severe",   "fit_for_duty": False, "description": "Severe PTSD symptoms; immediate intervention"},
        {"min_score": 60, "max_score": 80, "severity_band": "extreme",  "fit_for_duty": False, "description": "Extreme PTSD; urgent psychiatric referral"},
    ],
}

PHQ9_SEED = {
    "name": "Patient Health Questionnaire-9",
    "code": "PHQ-9",
    "category": "depression",
    "version": "1.0",
    "description": "9-item depression screening tool. Score range: 0–27.",
    "instructions": "Over the last 2 weeks, how often have you been bothered by any of the following problems?",
    "questions": [
        {"order_index": i + 1, "text": text, "subscale": None, "response_type": "likert",
         "options": [
             {"value": 0, "label": "Not at all"},
             {"value": 1, "label": "Several days"},
             {"value": 2, "label": "More than half the days"},
             {"value": 3, "label": "Nearly every day"},
         ], "weight": 1, "is_required": True}
        for i, text in enumerate([
            "Little interest or pleasure in doing things",
            "Feeling down, depressed, or hopeless",
            "Trouble falling or staying asleep, or sleeping too much",
            "Feeling tired or having little energy",
            "Poor appetite or overeating",
            "Feeling bad about yourself — or that you are a failure",
            "Trouble concentrating on things",
            "Moving or speaking so slowly that other people could have noticed, or being fidgety",
            "Thoughts that you would be better off dead or of hurting yourself",
        ])
    ],
    "scoring_rules": [
        {"min_score": 0,  "max_score": 4,  "severity_band": "normal",   "fit_for_duty": True,  "description": "Minimal depression"},
        {"min_score": 5,  "max_score": 9,  "severity_band": "mild",     "fit_for_duty": True,  "description": "Mild depression; watchful waiting"},
        {"min_score": 10, "max_score": 14, "severity_band": "moderate", "fit_for_duty": False, "description": "Moderate depression; treatment plan needed"},
        {"min_score": 15, "max_score": 19, "severity_band": "severe",   "fit_for_duty": False, "description": "Moderately severe depression"},
        {"min_score": 20, "max_score": 27, "severity_band": "extreme",  "fit_for_duty": False, "description": "Severe depression; urgent referral"},
    ],
}

GAD7_SEED = {
    "name": "Generalized Anxiety Disorder-7",
    "code": "GAD-7",
    "category": "anxiety",
    "version": "1.0",
    "description": "7-item anxiety screening tool. Score range: 0–21.",
    "instructions": "Over the last 2 weeks, how often have you been bothered by the following problems?",
    "questions": [
        {"order_index": i + 1, "text": text, "subscale": None, "response_type": "likert",
         "options": [
             {"value": 0, "label": "Not at all"},
             {"value": 1, "label": "Several days"},
             {"value": 2, "label": "More than half the days"},
             {"value": 3, "label": "Nearly every day"},
         ], "weight": 1, "is_required": True}
        for i, text in enumerate([
            "Feeling nervous, anxious, or on edge",
            "Not being able to stop or control worrying",
            "Worrying too much about different things",
            "Trouble relaxing",
            "Being so restless that it's hard to sit still",
            "Becoming easily annoyed or irritable",
            "Feeling afraid as if something awful might happen",
        ])
    ],
    "scoring_rules": [
        {"min_score": 0,  "max_score": 4,  "severity_band": "normal",   "fit_for_duty": True,  "description": "Minimal anxiety"},
        {"min_score": 5,  "max_score": 9,  "severity_band": "mild",     "fit_for_duty": True,  "description": "Mild anxiety"},
        {"min_score": 10, "max_score": 14, "severity_band": "moderate", "fit_for_duty": False, "description": "Moderate anxiety; evaluate for therapy"},
        {"min_score": 15, "max_score": 21, "severity_band": "severe",   "fit_for_duty": False, "description": "Severe anxiety; referral recommended"},
    ],
}

INSTRUMENTS = [PCL5_SEED, PHQ9_SEED, GAD7_SEED]
