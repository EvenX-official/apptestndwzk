"""
Privacy-First Consent Service.

Implements the Uganda DPA 2019 data-ownership model:
  - Only the patient (data subject) may issue consent tokens.
  - Each token encodes: patient, requester, scope, expiry, max_uses.
  - Tokens are single-use by default; all redemptions are audit-logged.
  - Revocation is immediate and permanent.
  - An employer or any third party WITHOUT a valid token receives
    ONLY de-identified aggregate statistics — never individual PHI.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import List, Optional

from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import generate_consent_token, decode_consent_token
from app.models.consent import ConsentToken
from app.models.user import User
from app.schemas.consent import ConsentTokenCreate, ConsentTokenIssued


class ConsentError(Exception):
    pass


class ConsentService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def issue_token(
        self,
        patient_user: User,
        payload: ConsentTokenCreate,
    ) -> ConsentTokenIssued:
        """Patient grants a time-limited, scoped consent token to a requester."""
        # Validate scope list
        try:
            scopes = payload.validated_scopes()
        except ValueError as e:
            raise ConsentError(str(e))

        # Confirm requester exists
        requester = await self.db.get(User, payload.requester_id)
        if requester is None or not requester.is_active:
            raise ConsentError("Requester not found or inactive")

        # Generate signed JWT
        signed_jwt = generate_consent_token(
            patient_id=str(patient_user.id),
            scope=",".join(scopes),
            requester_id=str(payload.requester_id),
            expires_hours=payload.expires_hours,
        )

        # Decode to extract jti + expiry for DB record
        decoded = decode_consent_token(signed_jwt)
        expires_at = datetime.fromtimestamp(decoded["exp"], tz=timezone.utc)

        token_record = ConsentToken(
            patient_id=patient_user.id,
            requester_id=payload.requester_id,
            scope=",".join(scopes),
            jti=decoded["jti"],
            expires_at=expires_at,
            max_uses=payload.max_uses,
            use_count=0,
            is_revoked=False,
            purpose=payload.purpose,
        )
        self.db.add(token_record)
        await self.db.flush()
        await self.db.refresh(token_record)

        return ConsentTokenIssued(
            id=token_record.id,
            scope=token_record.scope,
            expires_at=token_record.expires_at,
            max_uses=token_record.max_uses,
            use_count=token_record.use_count,
            is_revoked=token_record.is_revoked,
            purpose=token_record.purpose,
            created_at=token_record.created_at,
            token=signed_jwt,
        )

    async def redeem_token(
        self,
        signed_jwt: str,
        requesting_user_id: uuid.UUID,
    ) -> ConsentToken:
        """
        Validate and consume a consent token.
        Raises ConsentError if token is invalid, revoked, expired, or
        the requester does not match.
        """
        try:
            decoded = decode_consent_token(signed_jwt)
        except JWTError as e:
            raise ConsentError(f"Invalid token: {e}")

        jti = decoded.get("jti")
        stmt = select(ConsentToken).where(ConsentToken.jti == jti)
        result = await self.db.execute(stmt)
        token = result.scalar_one_or_none()

        if token is None:
            raise ConsentError("Consent token not found")
        if token.is_revoked:
            raise ConsentError("Consent token has been revoked by the patient")
        if not token.is_valid:
            raise ConsentError("Consent token is expired or usage limit reached")
        if token.requester_id != requesting_user_id:
            raise ConsentError("Token was not issued to you")

        # Consume one use
        token.use_count += 1
        await self.db.flush()
        return token

    async def revoke_token(
        self,
        token_id: uuid.UUID,
        patient_user_id: uuid.UUID,
    ) -> None:
        """Patient revokes a previously issued token."""
        token = await self.db.get(ConsentToken, token_id)
        if token is None:
            raise ConsentError("Consent token not found")
        if token.patient_id != patient_user_id:
            raise ConsentError("You can only revoke your own consent tokens")
        if token.is_revoked:
            raise ConsentError("Token is already revoked")

        token.is_revoked = True
        token.revoked_at = datetime.now(tz=timezone.utc)
        await self.db.flush()

    async def list_patient_tokens(self, patient_id: uuid.UUID) -> List[ConsentToken]:
        stmt = (
            select(ConsentToken)
            .where(ConsentToken.patient_id == patient_id)
            .order_by(ConsentToken.created_at.desc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())
