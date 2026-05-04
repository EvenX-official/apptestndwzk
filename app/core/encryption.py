"""
Field-level encryption for PHI (Protected Health Information).

Algorithm : AES-256-GCM  — authenticated encryption with associated data (AEAD)
Encoding  : Base64url (no padding) stored as TEXT in PostgreSQL
Compliance: Uganda Data Protection and Privacy Act 2019, s.17 (security safeguards)

Usage:
    encrypted = encrypt_field("John Doe")
    plaintext = decrypt_field(encrypted)
"""
from __future__ import annotations

import base64
import json
import os
from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings

_NONCE_BYTES = 12   # 96-bit nonce — GCM standard
_VERSION = 1        # ciphertext envelope version for future rotation


def _get_key() -> bytes:
    return bytes.fromhex(get_settings().FIELD_ENCRYPTION_KEY)


def encrypt_field(plaintext: str, aad: Optional[bytes] = None) -> str:
    """Encrypt a UTF-8 string.  Returns a versioned, base64url-encoded token."""
    if plaintext is None:
        return None  # type: ignore[return-value]
    key = _get_key()
    aesgcm = AESGCM(key)
    nonce = os.urandom(_NONCE_BYTES)
    ct = aesgcm.encrypt(nonce, plaintext.encode(), aad)
    envelope = {"v": _VERSION, "n": base64.b64encode(nonce).decode(), "c": base64.b64encode(ct).decode()}
    return base64.urlsafe_b64encode(json.dumps(envelope, separators=(",", ":")).encode()).decode().rstrip("=")


def decrypt_field(token: str, aad: Optional[bytes] = None) -> str:
    """Decrypt a token produced by ``encrypt_field``."""
    if token is None:
        return None  # type: ignore[return-value]
    padding = "=" * (-len(token) % 4)
    envelope = json.loads(base64.urlsafe_b64decode(token + padding))
    if envelope["v"] != _VERSION:
        raise ValueError(f"Unsupported ciphertext version: {envelope['v']}")
    key = _get_key()
    aesgcm = AESGCM(key)
    nonce = base64.b64decode(envelope["n"])
    ct = base64.b64decode(envelope["c"])
    return aesgcm.decrypt(nonce, ct, aad).decode()


def encrypt_json(data: dict, aad: Optional[bytes] = None) -> str:
    return encrypt_field(json.dumps(data, separators=(",", ":")), aad)


def decrypt_json(token: str, aad: Optional[bytes] = None) -> dict:
    return json.loads(decrypt_field(token, aad))
