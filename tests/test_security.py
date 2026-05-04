"""Unit tests for JWT and password security utilities."""
import os
import time

import pytest
from jose import JWTError

os.environ.setdefault("FIELD_ENCRYPTION_KEY", "a" * 64)
os.environ.setdefault("SECRET_KEY", "test_secret_key_not_for_production_use_here_x")


from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    generate_consent_token,
    decode_consent_token,
    hash_password,
    verify_password,
)


def test_password_hash_and_verify():
    pw = "SecurePass1!"
    h = hash_password(pw)
    assert h != pw
    assert verify_password(pw, h)
    assert not verify_password("WrongPass1!", h)


def test_access_token_roundtrip():
    token = create_access_token("user-123", "clinician")
    payload = decode_token(token)
    assert payload["sub"] == "user-123"
    assert payload["role"] == "clinician"
    assert payload["type"] == "access"


def test_refresh_token_type():
    token = create_refresh_token("user-456", "patient")
    payload = decode_token(token)
    assert payload["type"] == "refresh"


def test_consent_token_fields():
    token = generate_consent_token(
        patient_id="pat-1",
        scope="fit_for_duty",
        requester_id="emp-1",
        expires_hours=24,
    )
    payload = decode_consent_token(token)
    assert payload["sub"] == "pat-1"
    assert payload["req"] == "emp-1"
    assert payload["scope"] == "fit_for_duty"
    assert payload["type"] == "consent"
    assert "jti" in payload


def test_consent_token_rejects_access_token():
    access = create_access_token("user-1", "patient")
    with pytest.raises(JWTError, match="Not a consent token"):
        decode_consent_token(access)


def test_tampered_token_rejected():
    token = create_access_token("user-1", "patient")
    bad = token[:-5] + "XXXXX"
    with pytest.raises(JWTError):
        decode_token(bad)
