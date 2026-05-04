"""
Assessment catalogue models.

Supports parameterized instruments (PCL-5, PHQ-9, GAD-7, custom debriefings).
The question bank and scoring thresholds are stored as structured JSON so new
instruments can be added without schema changes.
"""
from __future__ import annotations

import uuid
from typing import List, Optional

from sqlalchemy import Boolean, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDMixin


class Assessment(Base, UUIDMixin, TimestampMixin):
    """
    ERD Node: assessments
    ─────────────────────────────────────────────────────────────────────────
    id              UUID PK
    name            TEXT  (e.g. "PCL-5", "PHQ-9", "Post-Incident Debriefing")
    code            TEXT  UNIQUE  (machine-readable slug)
    category        ENUM  (ptsd | anxiety | depression | debriefing | custom)
    description     TEXT
    version         TEXT
    instructions    TEXT
    is_active       BOOL
    """
    __tablename__ = "assessments"

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    category: Mapped[str] = mapped_column(
        Enum("ptsd", "anxiety", "depression", "debriefing", "custom", name="assessment_category"),
        nullable=False, index=True
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    version: Mapped[str] = mapped_column(String(16), nullable=False, default="1.0")
    instructions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # ── Relationships ─────────────────────────────────────────────────────────
    questions: Mapped[List["Question"]] = relationship(
        "Question", back_populates="assessment", order_by="Question.order_index"
    )
    scoring_rules: Mapped[List["ScoringRule"]] = relationship(
        "ScoringRule", back_populates="assessment", order_by="ScoringRule.min_score"
    )

    def __repr__(self) -> str:
        return f"<Assessment code={self.code} version={self.version}>"


class Question(Base, UUIDMixin, TimestampMixin):
    """
    ERD Node: questions
    ─────────────────────────────────────────────────────────────────────────
    id              UUID PK
    assessment_id   UUID FK → assessments.id
    order_index     INT
    text            TEXT  — question stem
    subscale        TEXT  — optional subscale grouping (e.g. "intrusion")
    response_type   ENUM  (likert | yes_no | free_text | multi_select)
    options         JSONB — [{value: 0, label: "Not at all"}, ...]
    weight          INT   — score multiplier (default 1)
    is_required     BOOL
    """
    __tablename__ = "questions"

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assessments.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    subscale: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    response_type: Mapped[str] = mapped_column(
        Enum("likert", "yes_no", "free_text", "multi_select", name="response_type"),
        nullable=False, default="likert"
    )
    options: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    weight: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    assessment: Mapped["Assessment"] = relationship("Assessment", back_populates="questions")

    def __repr__(self) -> str:
        return f"<Question id={self.id} order={self.order_index}>"


class ScoringRule(Base, UUIDMixin, TimestampMixin):
    """
    ERD Node: scoring_rules
    ─────────────────────────────────────────────────────────────────────────
    Maps total_score ranges to severity_band and fit_for_duty decision.

    Example (PCL-5 total 0–80):
      0–20   → normal    → fit=True
      21–32  → mild      → fit=True
      33–44  → moderate  → fit=False
      45–59  → severe    → fit=False
      60–80  → extreme   → fit=False
    """
    __tablename__ = "scoring_rules"

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assessments.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    min_score: Mapped[int] = mapped_column(Integer, nullable=False)
    max_score: Mapped[int] = mapped_column(Integer, nullable=False)
    severity_band: Mapped[str] = mapped_column(
        Enum("normal", "mild", "moderate", "severe", "extreme", name="severity_band"),
        nullable=False
    )
    fit_for_duty: Mapped[bool] = mapped_column(Boolean, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    assessment: Mapped["Assessment"] = relationship("Assessment", back_populates="scoring_rules")
