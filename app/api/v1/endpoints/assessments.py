"""
Assessment endpoints.

GET  /assessments/                   — list active instruments (all authenticated users)
GET  /assessments/{code}             — get full instrument with questions
POST /assessments/submit             — submit responses (patient or clinician)
GET  /assessments/results/{id}       — get own result (patient) or full result (clinician)
GET  /assessments/instruments/seed   — seed built-in instruments (ADMIN only)
"""
from __future__ import annotations

import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_action
from app.core.database import get_db
from app.core.rbac import Permission, Role, TokenData, require_permission, require_roles
from app.models.assessment import Assessment, Question, ScoringRule
from app.models.patient import AssessmentResult, PatientRecord
from app.schemas.assessment import (
    AssessmentOut,
    AssessmentResultOut,
    AssessmentResultOutFull,
    AssessmentSubmission,
)
from app.services.assessment_engine import AssessmentService, INSTRUMENTS

router = APIRouter(prefix="/assessments", tags=["Assessments"])


@router.get("/", response_model=List[AssessmentOut])
async def list_assessments(
    current_user: TokenData = Depends(require_permission(Permission.SUBMIT_ASSESSMENT)),
    db: AsyncSession = Depends(get_db),
) -> List[AssessmentOut]:
    """Return all active assessment instruments."""
    result = await db.execute(
        select(Assessment).where(Assessment.is_active.is_(True)).order_by(Assessment.name)
    )
    assessments = result.scalars().all()
    out = []
    for a in assessments:
        await db.refresh(a, ["questions", "scoring_rules"])
        out.append(AssessmentOut.model_validate(a))
    return out


@router.get("/instruments/seed", status_code=status.HTTP_201_CREATED)
async def seed_instruments(
    current_user: TokenData = Depends(require_roles(Role.ADMIN, Role.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """
    Seed the three built-in instruments (PCL-5, PHQ-9, GAD-7).
    Idempotent — skips any instrument whose code already exists.
    """
    seeded = []
    for spec in INSTRUMENTS:
        exists = await db.execute(
            select(Assessment).where(Assessment.code == spec["code"])
        )
        if exists.scalar_one_or_none():
            continue

        assessment = Assessment(
            name=spec["name"],
            code=spec["code"],
            category=spec["category"],
            description=spec.get("description"),
            version=spec.get("version", "1.0"),
            instructions=spec.get("instructions"),
        )
        db.add(assessment)
        await db.flush()

        for q_spec in spec["questions"]:
            q = Question(
                assessment_id=assessment.id,
                order_index=q_spec["order_index"],
                text=q_spec["text"],
                subscale=q_spec.get("subscale"),
                response_type=q_spec["response_type"],
                options=q_spec.get("options"),
                weight=q_spec.get("weight", 1),
                is_required=q_spec.get("is_required", True),
            )
            db.add(q)

        for r_spec in spec["scoring_rules"]:
            rule = ScoringRule(
                assessment_id=assessment.id,
                min_score=r_spec["min_score"],
                max_score=r_spec["max_score"],
                severity_band=r_spec["severity_band"],
                fit_for_duty=r_spec["fit_for_duty"],
                description=r_spec.get("description"),
            )
            db.add(rule)

        seeded.append(spec["code"])

    await db.flush()
    return {"seeded": seeded, "skipped": [s["code"] for s in INSTRUMENTS if s["code"] not in seeded]}


@router.get("/{code}", response_model=AssessmentOut)
async def get_assessment(
    code: str,
    current_user: TokenData = Depends(require_permission(Permission.SUBMIT_ASSESSMENT)),
    db: AsyncSession = Depends(get_db),
) -> AssessmentOut:
    """Retrieve a single instrument by its code slug."""
    result = await db.execute(
        select(Assessment).where(Assessment.code == code, Assessment.is_active.is_(True))
    )
    assessment = result.scalar_one_or_none()
    if assessment is None:
        raise HTTPException(status_code=404, detail=f"Assessment '{code}' not found")
    await db.refresh(assessment, ["questions", "scoring_rules"])
    return AssessmentOut.model_validate(assessment)


@router.post("/submit", response_model=AssessmentResultOut, status_code=status.HTTP_201_CREATED)
async def submit_assessment(
    body: AssessmentSubmission,
    request: Request,
    current_user: TokenData = Depends(require_permission(Permission.SUBMIT_ASSESSMENT)),
    db: AsyncSession = Depends(get_db),
) -> AssessmentResultOut:
    """
    Submit responses to an assessment.

    - Patient role: submits for their own record
    - Clinician role: may administer on behalf of a patient (pass patient_record_id in body)
    """
    # Resolve patient record
    if current_user.role == Role.PATIENT:
        pr_result = await db.execute(
            select(PatientRecord).where(PatientRecord.user_id == current_user.user_id)
        )
        patient_record = pr_result.scalar_one_or_none()
        if patient_record is None:
            raise HTTPException(status_code=404, detail="No patient record found for your account")
        clinician_id = None
    else:
        # Clinician must supply patient_record_id via query param
        raise HTTPException(
            status_code=422,
            detail="Clinicians must use POST /patients/{record_id}/assessments/submit"
        )

    svc = AssessmentService(db)
    result = await svc.submit_assessment(body, patient_record, clinician_id)

    await db.refresh(result, ["assessment"])
    from app.core.encryption import decrypt_json
    scores = decrypt_json(result.scores_enc)

    await log_action(
        db, "assessment.submitted", "assessment_result",
        actor_id=current_user.user_id, resource_id=str(result.id),
        ip_address=request.client.host if request.client else None,
        metadata={"assessment_code": result.assessment.code, "severity_band": result.severity_band},
    )

    return AssessmentResultOut(
        id=result.id,
        assessment_id=result.assessment_id,
        assessment_name=result.assessment.name,
        assessment_code=result.assessment.code,
        total_score=result.total_score,
        severity_band=result.severity_band,
        fit_for_duty=result.fit_for_duty,
        subscale_scores=scores.get("subscales", []),
        completed_at=result.completed_at,
        incident_date=result.incident_date,
    )


@router.post("/patients/{record_id}/submit", response_model=AssessmentResultOut, status_code=status.HTTP_201_CREATED)
async def clinician_submit_assessment(
    record_id: uuid.UUID,
    body: AssessmentSubmission,
    request: Request,
    current_user: TokenData = Depends(require_permission(Permission.SCORE_ASSESSMENT)),
    db: AsyncSession = Depends(get_db),
) -> AssessmentResultOut:
    """Clinician administers an assessment for a specific patient record."""
    patient_record = await db.get(PatientRecord, record_id)
    if patient_record is None:
        raise HTTPException(status_code=404, detail="Patient record not found")

    svc = AssessmentService(db)
    result = await svc.submit_assessment(body, patient_record, current_user.user_id)

    await db.refresh(result, ["assessment"])
    from app.core.encryption import decrypt_json
    scores = decrypt_json(result.scores_enc)

    await log_action(
        db, "assessment.clinician_submitted", "assessment_result",
        actor_id=current_user.user_id, resource_id=str(result.id),
        ip_address=request.client.host if request.client else None,
        metadata={"patient_record_id": str(record_id), "assessment_code": result.assessment.code},
    )

    return AssessmentResultOut(
        id=result.id,
        assessment_id=result.assessment_id,
        assessment_name=result.assessment.name,
        assessment_code=result.assessment.code,
        total_score=result.total_score,
        severity_band=result.severity_band,
        fit_for_duty=result.fit_for_duty,
        subscale_scores=scores.get("subscales", []),
        completed_at=result.completed_at,
        incident_date=result.incident_date,
    )


@router.get("/results/{result_id}", response_model=AssessmentResultOutFull)
async def get_result(
    result_id: uuid.UUID,
    request: Request,
    current_user: TokenData = Depends(require_permission(Permission.READ_ANY_ASSESSMENT)),
    db: AsyncSession = Depends(get_db),
) -> AssessmentResultOutFull:
    """Clinician retrieves full assessment result including raw responses and notes."""
    from app.core.encryption import decrypt_json, decrypt_field as df

    result_row = await db.get(AssessmentResult, result_id)
    if result_row is None:
        raise HTTPException(status_code=404, detail="Result not found")

    await db.refresh(result_row, ["assessment"])
    raw = decrypt_json(result_row.raw_responses_enc)
    scores = decrypt_json(result_row.scores_enc)

    await log_action(
        db, "assessment.result.read", "assessment_result",
        actor_id=current_user.user_id, resource_id=str(result_id),
        ip_address=request.client.host if request.client else None,
    )

    return AssessmentResultOutFull(
        id=result_row.id,
        assessment_id=result_row.assessment_id,
        assessment_name=result_row.assessment.name,
        assessment_code=result_row.assessment.code,
        total_score=result_row.total_score,
        severity_band=result_row.severity_band,
        fit_for_duty=result_row.fit_for_duty,
        subscale_scores=scores.get("subscales", []),
        completed_at=result_row.completed_at,
        incident_date=result_row.incident_date,
        raw_responses=raw,
        notes=df(result_row.notes_enc) if result_row.notes_enc else None,
        administered_by=result_row.administered_by,
    )
