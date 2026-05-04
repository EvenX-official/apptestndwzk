"""
Consent Token endpoints — Privacy-First data layer.

POST   /consent/                  — patient issues a consent token
GET    /consent/                  — patient lists their consent tokens
DELETE /consent/{token_id}        — patient revokes a token
POST   /consent/redeem            — requester consumes a token (employer/clinician)
"""
from __future__ import annotations

import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_action
from app.core.database import get_db
from app.core.rbac import Permission, Role, TokenData, get_current_user, require_permission
from app.models.user import User
from app.schemas.consent import ConsentTokenCreate, ConsentTokenIssued, ConsentTokenOut, ConsentUse
from app.services.consent_service import ConsentError, ConsentService

router = APIRouter(prefix="/consent", tags=["Consent"])


@router.post("/", response_model=ConsentTokenIssued, status_code=status.HTTP_201_CREATED)
async def issue_consent_token(
    body: ConsentTokenCreate,
    request: Request,
    current_user: TokenData = Depends(require_permission(Permission.GRANT_CONSENT)),
    db: AsyncSession = Depends(get_db),
) -> ConsentTokenIssued:
    """
    Patient grants a time-limited consent token to a specific requester.
    The signed JWT is returned ONCE — store it securely.
    """
    patient_user = await db.get(User, current_user.user_id)
    if patient_user is None:
        raise HTTPException(status_code=404, detail="User not found")

    svc = ConsentService(db)
    try:
        token = await svc.issue_token(patient_user, body)
    except ConsentError as e:
        raise HTTPException(status_code=400, detail=str(e))

    await log_action(
        db, "consent.token.issued", "consent_token",
        actor_id=current_user.user_id, resource_id=str(token.id),
        ip_address=request.client.host if request.client else None,
        metadata={"scope": token.scope, "requester_id": str(body.requester_id)},
    )
    return token


@router.get("/", response_model=List[ConsentTokenOut])
async def list_my_consent_tokens(
    current_user: TokenData = Depends(require_permission(Permission.GRANT_CONSENT)),
    db: AsyncSession = Depends(get_db),
) -> List[ConsentTokenOut]:
    """Patient retrieves all tokens they have issued."""
    svc = ConsentService(db)
    tokens = await svc.list_patient_tokens(current_user.user_id)
    return [ConsentTokenOut.model_validate(t) for t in tokens]


@router.delete("/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_consent_token(
    token_id: uuid.UUID,
    request: Request,
    current_user: TokenData = Depends(require_permission(Permission.REVOKE_CONSENT)),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Patient immediately revokes a consent token."""
    svc = ConsentService(db)
    try:
        await svc.revoke_token(token_id, current_user.user_id)
    except ConsentError as e:
        raise HTTPException(status_code=400, detail=str(e))

    await log_action(
        db, "consent.token.revoked", "consent_token",
        actor_id=current_user.user_id, resource_id=str(token_id),
        ip_address=request.client.host if request.client else None,
    )


@router.post("/redeem")
async def redeem_consent_token(
    body: ConsentUse,
    request: Request,
    current_user: TokenData = Depends(require_permission(Permission.USE_CONSENT_TOKEN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """
    Requester (clinician or employer) consumes a consent token.
    Returns the granted scope so the caller knows what data they may access.
    The token use-count is incremented atomically.
    """
    svc = ConsentService(db)
    try:
        token = await svc.redeem_token(body.token, current_user.user_id)
    except ConsentError as e:
        raise HTTPException(status_code=403, detail=str(e))

    await log_action(
        db, "consent.token.redeemed", "consent_token",
        actor_id=current_user.user_id, resource_id=str(token.id),
        ip_address=request.client.host if request.client else None,
        metadata={"scope": token.scope, "patient_id": str(token.patient_id)},
    )

    return {
        "granted": True,
        "scope": token.scope.split(","),
        "patient_id": str(token.patient_id),
        "token_id": str(token.id),
    }
