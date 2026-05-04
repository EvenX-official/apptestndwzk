"""
Authentication & authorization utilities.

- Password hashing  : PBKDF2-HMAC-SHA256
- JWT               : access + refresh tokens (HS256)
- RBAC              : role hierarchy enforcement
"""
from __future__ import annotations

import hashlib
import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import get_settings

settings = get_settings()

_pwd_context = CryptContext(
    schemes=["pbkdf2_sha256"],
    deprecated="auto",
    pbkdf2_sha256__rounds=settings.PBKDF2_ITERATIONS,
)


# ── Password utilities ────────────────────────────────────────────────────────

def hash_password(plain: str) -> str:
    return _pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return _pwd_context.verify(plain, hashed)


# ── JWT ───────────────────────────────────────────────────────────────────────

def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def create_access_token(subject: str, role: str, extra: Optional[dict] = None) -> str:
    expire = _utcnow() + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": subject,
        "role": role,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": _utcnow(),
        "exp": expire,
        **(extra or {}),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_refresh_token(subject: str, role: str) -> str:
    expire = _utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    payload = {
        "sub": subject,
        "role": role,
        "type": "refresh",
        "jti": str(uuid.uuid4()),
        "iat": _utcnow(),
        "exp": expire,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_token(token: str) -> dict:
    """Raises JWTError on invalid/expired tokens."""
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])


# ── Consent token ─────────────────────────────────────────────────────────────

def generate_consent_token(
    patient_id: str,
    scope: str,
    requester_id: str,
    expires_hours: int | None = None,
) -> str:
    """
    Produces a signed, time-limited disclosure token.
    The token grants a specific requester access to a specific data scope.
    """
    expire_h = expires_hours or settings.CONSENT_TOKEN_EXPIRE_HOURS
    expire = _utcnow() + timedelta(hours=expire_h)
    payload = {
        "sub": patient_id,
        "req": requester_id,
        "scope": scope,
        "type": "consent",
        "jti": str(uuid.uuid4()),
        "iat": _utcnow(),
        "exp": expire,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_consent_token(token: str) -> dict:
    payload = decode_token(token)
    if payload.get("type") != "consent":
        raise JWTError("Not a consent token")
    return payload


# ── HMAC audit signature ──────────────────────────────────────────────────────

def sign_audit_entry(data: str) -> str:
    """Produces an HMAC-SHA256 signature for an audit log entry."""
    key = settings.SECRET_KEY.encode()
    return hmac.new(key, data.encode(), hashlib.sha256).hexdigest()
