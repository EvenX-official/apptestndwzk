"""
Audit logging service.

Every access, write, or administrative action against PHI is recorded
with an HMAC-SHA256 signature so entries cannot be silently tampered with.
Implements Uganda DPA 2019 s.17 accountability requirements.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import sign_audit_entry
from app.models.audit import AuditLog


async def log_action(
    db: AsyncSession,
    action: str,
    resource_type: str,
    *,
    actor_id: Optional[uuid.UUID] = None,
    resource_id: Optional[str] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    request_id: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> None:
    """Append an immutable, signed audit entry."""
    occurred_at = datetime.now(tz=timezone.utc)
    sig_data = f"{actor_id}|{action}|{resource_id or ''}|{occurred_at.isoformat()}"
    signature = sign_audit_entry(sig_data)

    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        ip_address=ip_address,
        user_agent=user_agent,
        request_id=request_id,
        log_metadata=metadata,
        occurred_at=occurred_at,
        signature=signature,
    )
    db.add(entry)
    # Do not flush here — caller controls the transaction boundary
