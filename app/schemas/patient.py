"""Pydantic schemas for Patient Record operations."""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field


class PatientRecordCreate(BaseModel):
    date_of_birth: Optional[date] = None
    gender: Optional[str] = Field(None, max_length=32)
    service_branch: Optional[str] = Field(None, max_length=64)
    rank: Optional[str] = Field(None, max_length=64)
    years_of_service: Optional[int] = Field(None, ge=0, le=60)
    medical_history: Optional[str] = Field(None, max_length=4096)
    emergency_contact: Optional[str] = Field(None, max_length=256)


class PatientRecordUpdate(BaseModel):
    date_of_birth: Optional[date] = None
    gender: Optional[str] = Field(None, max_length=32)
    service_branch: Optional[str] = Field(None, max_length=64)
    rank: Optional[str] = Field(None, max_length=64)
    years_of_service: Optional[int] = Field(None, ge=0, le=60)
    medical_history: Optional[str] = Field(None, max_length=4096)
    emergency_contact: Optional[str] = Field(None, max_length=256)
    clinician_id: Optional[uuid.UUID] = None


class PatientRecordOut(BaseModel):
    """Safe output — PHI decrypted only when caller has appropriate role."""
    id: uuid.UUID
    user_id: uuid.UUID
    service_branch: Optional[str]
    rank: Optional[str]
    years_of_service: Optional[int]
    clinician_id: Optional[uuid.UUID]
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class PatientRecordOutFull(PatientRecordOut):
    """PHI-inclusive output — CLINICIAN and PATIENT (own record) only."""
    date_of_birth: Optional[date] = None
    gender: Optional[str] = None
    medical_history: Optional[str] = None
    emergency_contact: Optional[str] = None
