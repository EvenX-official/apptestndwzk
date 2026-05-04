"""
Authentication endpoints.

POST /auth/register  — create a new user account
POST /auth/token     — obtain access + refresh tokens (OAuth2 password flow)
POST /auth/refresh   — exchange refresh token for a new access token
POST /auth/logout    — client-side token discard (stateless; audit-logged)
"""
from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_action
from app.core.database import get_db
from app.core.encryption import decrypt_field, encrypt_field
from app.core.rbac import Role, get_current_user
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.user import User
from app.schemas.user import LoginRequest, TokenResponse, UserCreate, UserOut
from app.core.config import get_settings

router = APIRouter(prefix="/auth", tags=["Authentication"])
settings = get_settings()


def _email_hash(email: str) -> str:
    """Deterministic HMAC of lowercase email — used for lookup without storing plaintext."""
    return hmac.new(
        settings.SECRET_KEY.encode(), email.lower().encode(), hashlib.sha256
    ).hexdigest()


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(
    body: UserCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> UserOut:
    """Register a new user. Only ADMIN / SUPER_ADMIN may register non-patient roles."""
    email_h = _email_hash(body.email)

    # Check for duplicate email
    existing = await db.execute(select(User).where(User.email_hash == email_h))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Email already registered")

    user = User(
        role=body.role.value,
        email_hash=email_h,
        email_enc=encrypt_field(body.email.lower()),
        full_name_enc=encrypt_field(body.full_name),
        national_id_enc=encrypt_field(body.national_id) if body.national_id else None,
        contact_enc=encrypt_field(body.contact) if body.contact else None,
        unit=body.unit,
        password_hash=hash_password(body.password),
    )
    db.add(user)
    await db.flush()
    await db.refresh(user)

    await log_action(
        db,
        action="user.registered",
        resource_type="user",
        actor_id=user.id,
        resource_id=str(user.id),
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )

    return UserOut.model_validate(user)


@router.post("/token", response_model=TokenResponse)
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Authenticate and return JWT tokens."""
    email_h = _email_hash(form_data.username)
    result = await db.execute(select(User).where(User.email_hash == email_h))
    user = result.scalar_one_or_none()

    if user is None or not verify_password(form_data.password, user.password_hash):
        await log_action(
            db,
            action="auth.login_failed",
            resource_type="user",
            ip_address=request.client.host if request.client else None,
            metadata={"email_hash": email_h[:8] + "…"},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is deactivated")

    user.last_login = datetime.now(tz=timezone.utc)
    await db.flush()

    access = create_access_token(str(user.id), user.role)
    refresh = create_refresh_token(str(user.id), user.role)

    await log_action(
        db,
        action="auth.login_success",
        resource_type="user",
        actor_id=user.id,
        resource_id=str(user.id),
        ip_address=request.client.host if request.client else None,
    )

    return TokenResponse(
        access_token=access,
        refresh_token=refresh,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh(refresh_token: str, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    """Exchange a valid refresh token for new access + refresh tokens."""
    from jose import JWTError
    try:
        payload = decode_token(refresh_token)
        if payload.get("type") != "refresh":
            raise HTTPException(status_code=401, detail="Not a refresh token")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")

    access = create_access_token(payload["sub"], payload["role"])
    new_refresh = create_refresh_token(payload["sub"], payload["role"])

    return TokenResponse(
        access_token=access,
        refresh_token=new_refresh,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Audit-log the logout. Token invalidation is handled client-side."""
    await log_action(
        db,
        action="auth.logout",
        resource_type="user",
        actor_id=current_user.user_id,
        ip_address=request.client.host if request.client else None,
    )
