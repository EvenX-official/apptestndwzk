"""
Immutable audit log — Uganda DPA 2019 s.17 compliance requirement.

Every data access, modification, and administrative action is recorded.
Rows are append-only (no UPDATE / DELETE); enforced at DB level via a trigger
(see migration). The signature field (HMAC-SHA256) provides tamper detection.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import INET, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UUIDMixin


class AuditLog(Base, UUIDMixin):
    """
    ERD Node: audit_logs
    ─────────────────────────────────────────────────────────────────────────
    id              UUID PK
    actor_id        UUID FK → users.id (nullable: system events)
    action          TEXT   — e.g. "patient.record.read", "consent.token.used"
    resource_type   TEXT   — e.g. "patient_record", "assessment_result"
    resource_id     TEXT   — UUID of the affected resource
    ip_address      INET
    user_agent      TEXT
    request_id      TEXT   — correlation ID from HTTP header
    metadata        JSONB  — additional structured context
    occurred_at     TIMESTAMPTZ  (NOT updated_at — immutable)
    signature       TEXT   — HMAC-SHA256(actor_id+action+resource_id+occurred_at)
    """
    __tablename__ = "audit_logs"

    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    ip_address: Mapped[Optional[str]] = mapped_column(INET, nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    request_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    log_metadata: Mapped[Optional[dict]] = mapped_column("metadata", JSONB, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    signature: Mapped[str] = mapped_column(Text, nullable=False)

    actor: Mapped[Optional["User"]] = relationship("User", back_populates="audit_logs")  # type: ignore[name-defined]

    def __repr__(self) -> str:
        return f"<AuditLog action={self.action} actor={self.actor_id}>"
