"""Unit tests for the field-level encryption module."""
import json
import os

import pytest


os.environ.setdefault("FIELD_ENCRYPTION_KEY", "a" * 64)
os.environ.setdefault("SECRET_KEY", "test_secret_key_not_for_production_use_here")


from app.core.encryption import decrypt_field, decrypt_json, encrypt_field, encrypt_json


def test_encrypt_decrypt_roundtrip():
    plaintext = "John Doe"
    token = encrypt_field(plaintext)
    assert token != plaintext
    assert decrypt_field(token) == plaintext


def test_different_nonces_each_call():
    token1 = encrypt_field("same text")
    token2 = encrypt_field("same text")
    assert token1 != token2  # different nonce → different ciphertext


def test_none_passthrough():
    assert encrypt_field(None) is None
    assert decrypt_field(None) is None


def test_json_roundtrip():
    data = {"score": 42, "band": "moderate", "fit": False}
    token = encrypt_json(data)
    recovered = decrypt_json(token)
    assert recovered == data


def test_tamper_detection():
    from cryptography.exceptions import InvalidTag
    token = encrypt_field("sensitive data")
    # corrupt the ciphertext
    import base64
    padding = "=" * (-len(token) % 4)
    envelope = json.loads(base64.urlsafe_b64decode(token + padding))
    envelope["c"] = "AAAA"  # corrupt
    bad_token = base64.urlsafe_b64encode(
        json.dumps(envelope).encode()
    ).decode().rstrip("=")
    with pytest.raises(Exception):
        decrypt_field(bad_token)
