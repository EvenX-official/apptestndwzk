"""
Application configuration — loaded from environment variables.
All secrets must be supplied via env; no defaults for production keys.
"""
from __future__ import annotations

import secrets
from functools import lru_cache
from typing import List, Literal

from pydantic import AnyHttpUrl, PostgresDsn, field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # ── Application ───────────────────────────────────────────────────────────
    APP_NAME: str = "MentalHealthMS"
    APP_VERSION: str = "1.0.0"
    ENVIRONMENT: Literal["development", "staging", "production"] = "development"
    DEBUG: bool = False

    # ── Security ──────────────────────────────────────────────────────────────
    SECRET_KEY: str = secrets.token_urlsafe(64)         # override in prod
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # 32-byte hex key for AES-256 field-level encryption (must be set in prod)
    FIELD_ENCRYPTION_KEY: str = secrets.token_hex(32)

    # PBKDF2 iterations for password hashing
    PBKDF2_ITERATIONS: int = 390_000

    # ── Consent Tokens ────────────────────────────────────────────────────────
    CONSENT_TOKEN_EXPIRE_HOURS: int = 72          # default validity window
    CONSENT_TOKEN_MAX_USES: int = 1               # single-use by default

    # ── Database ──────────────────────────────────────────────────────────────
    DATABASE_URL: PostgresDsn = "postgresql+asyncpg://postgres:postgres@localhost:5432/mhms"  # type: ignore[assignment]
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_ECHO: bool = False

    # ── CORS ──────────────────────────────────────────────────────────────────
    ALLOWED_ORIGINS: List[AnyHttpUrl] = []

    # ── Audit ─────────────────────────────────────────────────────────────────
    AUDIT_LOG_RETENTION_DAYS: int = 2555  # ~7 years, Uganda DPA requirement

    @field_validator("FIELD_ENCRYPTION_KEY")
    @classmethod
    def key_must_be_32_bytes(cls, v: str) -> str:
        if len(bytes.fromhex(v)) != 32:
            raise ValueError("FIELD_ENCRYPTION_KEY must be a 64-character hex string (32 bytes)")
        return v

    model_config = {"env_file": ".env", "case_sensitive": True}


@lru_cache
def get_settings() -> Settings:
    return Settings()
