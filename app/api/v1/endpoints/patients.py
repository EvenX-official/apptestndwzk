"""
Patient Record endpoints.

GET    /patients/me              — patient views own record
POST   /patients/                — clinician/admin creates patient record
GET    /patients/{id}            — clinician reads a patient record (PHI decrypted)
PATCH  /patients/{id}            — clinician updates record
GET    /patients/{id}/history    — clinician views all assessment results
"""
from __future__ import annotations

import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_action
from app.core.database import get_db
from app.core.encryption import decrypt_field, encrypt_field
from app.core.rbac import Permission, Role, TokenData, get_current_user, require_permission
from app.models.patient import AssessmentResult, PatientRecord
from app.models.user import User
from app.schemas.assessment import AssessmentResultOut
from app.schemas.patient import PatientRecordCreate, PatientRecordOut, PatientRecordOutFull, PatientRecordUpdate

router = APIRouter(prefix="/patients", tags=["Patients"])


async def _get_record_or_404(db: AsyncSession, record_id: uuid.UUID) -> PatientRecord:
    record = await db.get(PatientRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Patient record not found")
    return record


def _decrypt_record(record: PatientRecord) -> PatientRecordOutFull:
    return PatientRecordOutFull(
        id=record.id,
        user_id=record.user_id,
        service_branch=record.service_branch,
        rank=record.rank,
        years_of_service=record.years_of_service,
        clinician_id=record.clinician_id,
        is_active=record.is_active,
        created_at=record.created_at,
        updated_at=record.updated_at,
        date_of_birth=decrypt_field(record.date_of_birth_enc) if record.date_of_birth_enc else None,
        gender=decrypt_field(record.gender_enc) if record.gender_enc else None,
        medical_history=decrypt_field(record.medical_history_enc) if record.medical_history_enc else None,
        emergency_contact=decrypt_field(record.emergency_contact_enc) if record.emergency_contact_enc else None,
    )


@router.get("/me", response_model=PatientRecordOutFull)
async def get_own_record(
    request: Request,
    current_user: TokenData = Depends(require_permission(Permission.READ_OWN_RECORD)),
    db: AsyncSession = Depends(get_db),
) -> PatientRecordOutFull:
    """Patients retrieve their own full record (PHI decrypted)."""
    result = await db.execute(
        select(PatientRecord).where(PatientRecord.user_id == current_user.user_id)
    )
    record = result.scalar_one_or_none()
    if record is None:
        raise HTTPException(status_code=404, detail="No patient record found for your account")

    await log_action(
        db, "patient.record.self_read", "patient_record",
        actor_id=current_user.user_id, resource_id=str(record.id),
        ip_address=request.client.host if request.client else None,
    )
    return _decrypt_record(record)


@router.post("/", response_model=PatientRecordOut, status_code=status.HTTP_201_CREATED)
async def create_patient_record(
    body: PatientRecordCreate,
    patient_user_id: uuid.UUID,
    request: Request,
    current_user: TokenData = Depends(require_permission(Permission.WRITE_ANY_RECORD)),
    db: AsyncSession = Depends(get_db),
) -> PatientRecordOut:
    """Clinician creates a patient record for an existing user."""
    user = await db.get(User, patient_user_id)
    if user is None or user.role != Role.PATIENT.value:
        raise HTTPException(status_code=404, detail="Patient user not found")

    existing = await db.execute(
        select(PatientRecord).where(PatientRecord.user_id == patient_user_id)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Patient record already exists")

    record = PatientRecord(
        user_id=patient_user_id,
        date_of_birth_enc=encrypt_field(str(body.date_of_birth)) if body.date_of_birth else None,
        gender_enc=encrypt_field(body.gender) if body.gender else None,
        service_branch=body.service_branch,
        rank=body.rank,
        years_of_service=body.years_of_service,
        medical_history_enc=encrypt_field(body.medical_history) if body.medical_history else None,
        emergency_contact_enc=encrypt_field(body.emergency_contact) if body.emergency_contact else None,
        clinician_id=current_user.user_id,
    )
    db.add(record)
    await db.flush()
    await db.refresh(record)

    await log_action(
        db, "patient.record.created", "patient_record",
        actor_id=current_user.user_id, resource_id=str(record.id),
        ip_address=request.client.host if request.client else None,
    )
    return PatientRecordOut.model_validate(record)


@router.get("/{record_id}", response_model=PatientRecordOutFull)
async def get_patient_record(
    record_id: uuid.UUID,
    request: Request,
    current_user: TokenData = Depends(require_permission(Permission.READ_ANY_RECORD)),
    db: AsyncSession = Depends(get_db),
) -> PatientRecordOutFull:
    """Clinician reads a patient record with all PHI decrypted."""
    record = await _get_record_or_404(db, record_id)

    await log_action(
        db, "patient.record.read", "patient_record",
        actor_id=current_user.user_id, resource_id=str(record_id),
        ip_address=request.client.host if request.client else None,
    )
    return _decrypt_record(record)


@router.patch("/{record_id}", response_model=PatientRecordOut)
async def update_patient_record(
    record_id: uuid.UUID,
    body: PatientRecordUpdate,
    request: Request,
    current_user: TokenData = Depends(require_permission(Permission.WRITE_ANY_RECORD)),
    db: AsyncSession = Depends(get_db),
) -> PatientRecordOut:
    """Clinician updates a patient record."""
    record = await _get_record_or_404(db, record_id)

    if body.date_of_birth is not None:
        record.date_of_birth_enc = encrypt_field(str(body.date_of_birth))
    if body.gender is not None:
        record.gender_enc = encrypt_field(body.gender)
    if body.service_branch is not None:
        record.service_branch = body.service_branch
    if body.rank is not None:
        record.rank = body.rank
    if body.years_of_service is not None:
        record.years_of_service = body.years_of_service
    if body.medical_history is not None:
        record.medical_history_enc = encrypt_field(body.medical_history)
    if body.emergency_contact is not None:
        record.emergency_contact_enc = encrypt_field(body.emergency_contact)
    if body.clinician_id is not None:
        record.clinician_id = body.clinician_id

    await db.flush()
    await log_action(
        db, "patient.record.updated", "patient_record",
        actor_id=current_user.user_id, resource_id=str(record_id),
        ip_address=request.client.host if request.client else None,
        metadata={"fields": [k for k, v in body.model_dump().items() if v is not None]},
    )
    return PatientRecordOut.model_validate(record)


@router.get("/{record_id}/history", response_model=List[AssessmentResultOut])
async def get_assessment_history(
    record_id: uuid.UUID,
    request: Request,
    current_user: TokenData = Depends(require_permission(Permission.READ_ANY_ASSESSMENT)),
    db: AsyncSession = Depends(get_db),
) -> List[AssessmentResultOut]:
    """Clinician retrieves all assessment results for a patient."""
    from app.models.assessment import Assessment
    from app.core.encryption import decrypt_json

    record = await _get_record_or_404(db, record_id)

    results_q = await db.execute(
        select(AssessmentResult)
        .where(AssessmentResult.patient_record_id == record_id)
        .order_by(AssessmentResult.completed_at.desc())
    )
    results = results_q.scalars().all()

    output = []
    for r in results:
        await db.refresh(r, ["assessment"])
        scores = decrypt_json(r.scores_enc)
        subscales = [
            {"subscale": s["subscale"], "score": s["score"], "max_possible": s["max_possible"]}
            for s in scores.get("subscales", [])
        ]
        output.append(AssessmentResultOut(
            id=r.id,
            assessment_id=r.assessment_id,
            assessment_name=r.assessment.name,
            assessment_code=r.assessment.code,
            total_score=r.total_score,
            severity_band=r.severity_band,
            fit_for_duty=r.fit_for_duty,
            subscale_scores=subscales,
            completed_at=r.completed_at,
            incident_date=r.incident_date,
        ))

    await log_action(
        db, "patient.history.read", "assessment_result",
        actor_id=current_user.user_id, resource_id=str(record_id),
        ip_address=request.client.host if request.client else None,
    )
    return output
