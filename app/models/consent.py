"""
Consent token model — Privacy-First data ownership layer.

Under the Uganda Data Protection and Privacy Act 2019 (s.9, s.12):
  - Personal data may only be processed with explicit, informed consent.
  - Consent may be withdrawn at any time.

A ConsentToken is a cryptographically signed, time-limited, single-use
(by default) authorization for a specific requester to access a defined
data scope belonging to a patient. Without a valid token, employers and
third parties receive NO individual data — only de-identified aggregates.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDMixin


class ConsentToken(Base, UUIDMixin, TimestampMixin):
    """
    ERD Node: consent_tokens
    ─────────────────────────────────────────────────────────────────────────
    id              UUID PK
    patient_id      UUID FK → users.id   (data owner)
    requester_id    UUID FK → users.id   (who requested access)
    scope           TEXT   — comma-delimited data scope (e.g. "fit_for_duty")
    jti             TEXT   UNIQUE — JWT ID of the signed consent JWT
    expires_at      TIMESTAMPTZ
    max_uses        INT    — 0 = unlimited
    use_count       INT
    is_revoked      BOOL
    revoked_at      TIMESTAMPTZ
    purpose         TEXT   — plain-language purpose statement (shown to patient)
    """
    __tablename__ = "consent_tokens"

    patient_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    requester_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    scope: Mapped[str] = mapped_column(String(256), nullable=False)
    jti: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    max_uses: Mapped[int] = mapped_column(default=1, nullable=False)
    use_count: Mapped[int] = mapped_column(default=0, nullable=False)
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    purpose: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Relationships ─────────────────────────────────────────────────────────
    patient: Mapped["User"] = relationship("User", foreign_keys=[patient_id], back_populates="granted_consents")  # type: ignore[name-defined]
    requester: Mapped["User"] = relationship("User", foreign_keys=[requester_id], back_populates="received_consents")  # type: ignore[name-defined]

    @property
    def is_valid(self) -> bool:
        from datetime import timezone
        now = datetime.now(tz=timezone.utc)
        uses_ok = self.max_uses == 0 or self.use_count < self.max_uses
        return (
            not self.is_revoked
            and self.expires_at > now
            and uses_ok
        )

    def __repr__(self) -> str:
        return f"<ConsentToken id={self.id} scope={self.scope} valid={self.is_valid}>"
