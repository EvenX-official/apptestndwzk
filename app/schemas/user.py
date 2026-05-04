"""Pydantic schemas for User operations."""
from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.core.rbac import Role

_NAME_RE = re.compile(r"^[A-Za-z\s'\-]{2,128}$")


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(..., min_length=2, max_length=128)
    password: str = Field(..., min_length=12, max_length=128)
    role: Role = Role.PATIENT
    unit: Optional[str] = Field(None, max_length=128)
    national_id: Optional[str] = Field(None, max_length=32)
    contact: Optional[str] = Field(None, max_length=64)

    @field_validator("full_name")
    @classmethod
    def name_format(cls, v: str) -> str:
        if not _NAME_RE.match(v):
            raise ValueError("full_name contains invalid characters")
        return v.strip()

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if not re.search(r"[A-Z]", v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not re.search(r"[0-9]", v):
            raise ValueError("Password must contain at least one digit")
        if not re.search(r"[^A-Za-z0-9]", v):
            raise ValueError("Password must contain at least one special character")
        return v


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=128)
    contact: Optional[str] = Field(None, max_length=64)
    unit: Optional[str] = Field(None, max_length=128)
    is_active: Optional[bool] = None


class UserOut(BaseModel):
    id: uuid.UUID
    role: Role
    unit: Optional[str]
    is_active: bool
    created_at: datetime
    last_login: Optional[datetime]
    # PHI fields are NOT included — decryption is explicit in endpoints that need it

    model_config = {"from_attributes": True}


class UserOutFull(UserOut):
    """Extended schema returned only to CLINICIAN / ADMIN roles."""
    email: Optional[str] = None
    full_name: Optional[str] = None
    contact: Optional[str] = None
    national_id: Optional[str] = None


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)
