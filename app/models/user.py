"""
User model — covers all system actors.

PHI fields (full_name, national_id, contact) are stored AES-256-GCM encrypted.
The email column holds a deterministic HMAC-SHA256 hash for lookups alongside
the encrypted value — this prevents email enumeration while enabling dedup.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDMixin


class User(Base, UUIDMixin, TimestampMixin):
    """
    ERD Node: users
    ─────────────────────────────────────────────────────────────────────────
    id              UUID PK
    role            ENUM  (patient | clinician | admin | employer | super_admin)
    email_hash      TEXT  UNIQUE — HMAC-SHA256 of lower-cased email (for lookup)
    email_enc       TEXT  — encrypted email (AES-256-GCM)
    full_name_enc   TEXT  — encrypted full name
    national_id_enc TEXT  — encrypted national ID (NIN / service number)
    contact_enc     TEXT  — encrypted phone/address
    unit            TEXT  — non-sensitive organisational unit / department
    password_hash   TEXT  — PBKDF2-SHA256
    is_active       BOOL
    last_login      TIMESTAMPTZ
    """
    __tablename__ = "users"

    role: Mapped[str] = mapped_column(
        Enum("patient", "clinician", "admin", "employer", "super_admin", name="user_role"),
        nullable=False,
        index=True,
    )
    email_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    email_enc: Mapped[str] = mapped_column(Text, nullable=False)
    full_name_enc: Mapped[str] = mapped_column(Text, nullable=False)
    national_id_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    contact_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    unit: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_login: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # ── Relationships ─────────────────────────────────────────────────────────
    patient_record: Mapped[Optional["PatientRecord"]] = relationship(
        "PatientRecord", back_populates="user", uselist=False
    )
    audit_logs: Mapped[List["AuditLog"]] = relationship("AuditLog", back_populates="actor")
    granted_consents: Mapped[List["ConsentToken"]] = relationship(
        "ConsentToken", foreign_keys="ConsentToken.patient_id", back_populates="patient"
    )
    received_consents: Mapped[List["ConsentToken"]] = relationship(
        "ConsentToken", foreign_keys="ConsentToken.requester_id", back_populates="requester"
    )

    def __repr__(self) -> str:
        return f"<User id={self.id} role={self.role}>"
