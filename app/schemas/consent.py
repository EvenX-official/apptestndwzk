"""Pydantic schemas for Consent Token operations."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


ALLOWED_SCOPES = frozenset({
    "fit_for_duty",
    "assessment_summary",
    "full_assessment",
    "medical_history",
})


class ConsentTokenCreate(BaseModel):
    requester_id: uuid.UUID
    scope: str = Field(..., description="Comma-separated scope items, e.g. 'fit_for_duty'")
    expires_hours: int = Field(72, ge=1, le=720)
    max_uses: int = Field(1, ge=1, le=100)
    purpose: str = Field(..., max_length=512)

    def validated_scopes(self) -> list[str]:
        scopes = [s.strip() for s in self.scope.split(",") if s.strip()]
        invalid = set(scopes) - ALLOWED_SCOPES
        if invalid:
            raise ValueError(f"Unknown consent scopes: {invalid}")
        return scopes


class ConsentTokenOut(BaseModel):
    id: uuid.UUID
    scope: str
    expires_at: datetime
    max_uses: int
    use_count: int
    is_revoked: bool
    purpose: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class ConsentTokenIssued(ConsentTokenOut):
    """Returned once at creation — includes the signed JWT string."""
    token: str


class ConsentRevoke(BaseModel):
    token_id: uuid.UUID


class ConsentUse(BaseModel):
    """Body for an endpoint that consumes a consent token to retrieve data."""
    token: str   # the signed JWT
