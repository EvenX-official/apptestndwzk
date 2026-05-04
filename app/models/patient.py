"""
Patient record and clinical history models.

All clinical narrative fields are encrypted at rest.
The model never exposes plaintext — decryption happens in the service layer,
ensuring ORM queries never accidentally leak PHI.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean, Date, DateTime, Enum, ForeignKey,
    Integer, Numeric, String, Text
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDMixin


class PatientRecord(Base, UUIDMixin, TimestampMixin):
    """
    ERD Node: patient_records
    ─────────────────────────────────────────────────────────────────────────
    id                UUID PK
    user_id           UUID FK → users.id  UNIQUE
    date_of_birth_enc TEXT  — encrypted DOB
    gender_enc        TEXT  — encrypted gender
    service_branch    TEXT  — non-sensitive (e.g. "Police", "Prisons")
    rank              TEXT  — non-sensitive
    years_of_service  INT
    medical_history_enc TEXT — encrypted freeform medical history
    emergency_contact_enc TEXT
    clinician_id      UUID FK → users.id  (assigned clinician)
    is_active         BOOL
    """
    __tablename__ = "patient_records"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
        unique=True, nullable=False, index=True
    )
    date_of_birth_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    gender_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    service_branch: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    rank: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    years_of_service: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    medical_history_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    emergency_contact_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    clinician_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True, index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # ── Relationships ─────────────────────────────────────────────────────────
    user: Mapped["User"] = relationship("User", back_populates="patient_record")  # type: ignore[name-defined]
    clinician: Mapped[Optional["User"]] = relationship("User", foreign_keys=[clinician_id])  # type: ignore[name-defined]
    assessment_results: Mapped[List["AssessmentResult"]] = relationship(
        "AssessmentResult", back_populates="patient_record"
    )

    def __repr__(self) -> str:
        return f"<PatientRecord id={self.id} user_id={self.user_id}>"


class AssessmentResult(Base, UUIDMixin, TimestampMixin):
    """
    ERD Node: assessment_results
    ─────────────────────────────────────────────────────────────────────────
    id                  UUID PK
    patient_record_id   UUID FK → patient_records.id
    assessment_id       UUID FK → assessments.id
    administered_by     UUID FK → users.id (clinician)
    raw_responses_enc   TEXT  — encrypted JSON of question→answer map
    scores_enc          TEXT  — encrypted JSON scoring breakdown
    total_score         INT   — plaintext for aggregate queries only
    severity_band       ENUM  — (normal | mild | moderate | severe | extreme)
    fit_for_duty        BOOL  — computed binary flag
    notes_enc           TEXT  — encrypted clinician notes
    incident_date       DATE  — for post-incident debriefings (nullable)
    completed_at        TIMESTAMPTZ
    """
    __tablename__ = "assessment_results"

    patient_record_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("patient_records.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    assessment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assessments.id", ondelete="RESTRICT"),
        nullable=False, index=True
    )
    administered_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True
    )
    raw_responses_enc: Mapped[str] = mapped_column(Text, nullable=False)
    scores_enc: Mapped[str] = mapped_column(Text, nullable=False)
    total_score: Mapped[int] = mapped_column(Integer, nullable=False)
    severity_band: Mapped[str] = mapped_column(
        Enum("normal", "mild", "moderate", "severe", "extreme", name="severity_band"),
        nullable=False, index=True
    )
    fit_for_duty: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
    notes_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    incident_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # ── Relationships ─────────────────────────────────────────────────────────
    patient_record: Mapped["PatientRecord"] = relationship("PatientRecord", back_populates="assessment_results")
    assessment: Mapped["Assessment"] = relationship("Assessment")  # type: ignore[name-defined]
    clinician: Mapped[Optional["User"]] = relationship("User", foreign_keys=[administered_by])  # type: ignore[name-defined]

    def __repr__(self) -> str:
        return f"<AssessmentResult id={self.id} band={self.severity_band}>"
