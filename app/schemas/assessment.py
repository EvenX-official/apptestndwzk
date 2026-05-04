"""Pydantic schemas for Assessment Engine."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, model_validator


class QuestionOptionOut(BaseModel):
    value: int
    label: str


class QuestionOut(BaseModel):
    id: uuid.UUID
    order_index: int
    text: str
    subscale: Optional[str]
    response_type: str
    options: Optional[List[QuestionOptionOut]]
    weight: int
    is_required: bool

    model_config = {"from_attributes": True}


class ScoringRuleOut(BaseModel):
    min_score: int
    max_score: int
    severity_band: str
    fit_for_duty: bool
    description: Optional[str]

    model_config = {"from_attributes": True}


class AssessmentOut(BaseModel):
    id: uuid.UUID
    name: str
    code: str
    category: str
    description: Optional[str]
    version: str
    instructions: Optional[str]
    questions: List[QuestionOut]
    scoring_rules: List[ScoringRuleOut]

    model_config = {"from_attributes": True}


# ── Submission ────────────────────────────────────────────────────────────────

class QuestionResponse(BaseModel):
    question_id: uuid.UUID
    value: Any  # int for likert/yes_no, str for free_text, List[int] for multi_select


class AssessmentSubmission(BaseModel):
    assessment_id: uuid.UUID
    responses: List[QuestionResponse] = Field(..., min_length=1)
    incident_date: Optional[date] = None     # for post-incident debriefings
    notes: Optional[str] = Field(None, max_length=2048)

    @model_validator(mode="after")
    def no_duplicate_questions(self) -> "AssessmentSubmission":
        ids = [r.question_id for r in self.responses]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate question responses are not allowed")
        return self


# ── Result output ─────────────────────────────────────────────────────────────

class SubscaleScore(BaseModel):
    subscale: str
    score: int
    max_possible: int


class AssessmentResultOut(BaseModel):
    id: uuid.UUID
    assessment_id: uuid.UUID
    assessment_name: str
    assessment_code: str
    total_score: int
    severity_band: str
    fit_for_duty: bool
    subscale_scores: List[SubscaleScore]
    completed_at: datetime
    incident_date: Optional[date]

    model_config = {"from_attributes": True}


class AssessmentResultOutFull(AssessmentResultOut):
    """Includes PHI (raw responses, clinician notes) — CLINICIAN only."""
    raw_responses: Dict[str, Any]
    notes: Optional[str]
    administered_by: Optional[uuid.UUID]
