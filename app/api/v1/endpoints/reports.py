"""
Reporting endpoints — EMPLOYER-safe, fully de-identified.

GET  /reports/aggregate          — org-level de-identified report (EMPLOYER / ADMIN / CLINICIAN)
POST /reports/fit-for-duty       — binary individual check via consent token (EMPLOYER)
GET  /reports/audit-logs         — paginated audit trail (ADMIN / SUPER_ADMIN)
"""
from __future__ import annotations

import uuid
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_action
from app.core.database import get_db
from app.core.rbac import Permission, Role, TokenData, require_permission, require_roles
from app.models.patient import PatientRecord
from app.reports.deidentified_engine import ReportingEngine
from app.schemas.consent import ConsentUse
from app.schemas.report import FitForDutyCheck, OrgAggregateReport, ReportFilter
from app.services.consent_service import ConsentError, ConsentService

router = APIRouter(prefix="/reports", tags=["Reports"])


@router.get("/aggregate", response_model=OrgAggregateReport)
async def aggregate_report(
    request: Request,
    service_branch: Optional[str] = Query(None),
    unit: Optional[str] = Query(None),
    assessment_code: Optional[str] = Query(None),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    min_cohort_size: int = Query(5, ge=5, description="K-anonymity minimum cohort"),
    current_user: TokenData = Depends(
        require_roles(Role.EMPLOYER, Role.ADMIN, Role.CLINICIAN, Role.SUPER_ADMIN)
    ),
    db: AsyncSession = Depends(get_db),
) -> OrgAggregateReport:
    """
    Returns de-identified, aggregated assessment statistics.
    Cohorts below min_cohort_size are suppressed (k-anonymity).
    Available to EMPLOYER, ADMIN, CLINICIAN, SUPER_ADMIN.
    """
    filters = ReportFilter(
        service_branch=service_branch,
        unit=unit,
        assessment_code=assessment_code,
        date_from=date_from,
        date_to=date_to,
        min_cohort_size=min_cohort_size,
    )
    engine = ReportingEngine(db)
    report = await engine.generate_org_report(filters)

    await log_action(
        db, "report.aggregate.generated", "report",
        actor_id=current_user.user_id,
        resource_id=report.report_id,
        ip_address=request.client.host if request.client else None,
        metadata={"filters": filters.model_dump(exclude_none=True), "role": current_user.role.value},
    )
    return report


@router.post("/fit-for-duty", response_model=FitForDutyCheck)
async def fit_for_duty_check(
    body: ConsentUse,
    request: Request,
    assessment_code: Optional[str] = Query(None),
    current_user: TokenData = Depends(require_permission(Permission.READ_FIT_FOR_DUTY)),
    db: AsyncSession = Depends(get_db),
) -> FitForDutyCheck:
    """
    Returns a binary Fit-for-Duty status for one individual.

    Requires a valid consent token issued by the patient.
    The token must include 'fit_for_duty' in its scope.
    Returns ONLY: cleared / not_cleared / no_recent_assessment.
    No clinical details, scores, or PHI are returned.
    """
    # Verify and consume the consent token
    svc = ConsentService(db)
    try:
        token = await svc.redeem_token(body.token, current_user.user_id)
    except ConsentError as e:
        raise HTTPException(status_code=403, detail=str(e))

    if "fit_for_duty" not in token.scope.split(","):
        raise HTTPException(
            status_code=403,
            detail="Consent token does not grant 'fit_for_duty' scope"
        )

    # Resolve patient record
    pr_result = await db.execute(
        select(PatientRecord).where(PatientRecord.user_id == token.patient_id)
    )
    patient_record = pr_result.scalar_one_or_none()
    if patient_record is None:
        raise HTTPException(status_code=404, detail="Patient record not found")

    engine = ReportingEngine(db)
    check = await engine.fit_for_duty_check(
        patient_record_id=patient_record.id,
        assessment_code=assessment_code,
        consent_token_id=str(token.id),
    )

    await log_action(
        db, "report.fit_for_duty.checked", "assessment_result",
        actor_id=current_user.user_id,
        resource_id=str(patient_record.id),
        ip_address=request.client.host if request.client else None,
        metadata={
            "consent_token_id": str(token.id),
            "status": check.status,
            "requester_role": current_user.role.value,
        },
    )
    return check


@router.get("/audit-logs")
async def get_audit_logs(
    request: Request,
    resource_type: Optional[str] = Query(None),
    actor_id: Optional[uuid.UUID] = Query(None),
    action: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    current_user: TokenData = Depends(require_permission(Permission.VIEW_AUDIT_LOGS)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Paginated audit log access — ADMIN / SUPER_ADMIN only."""
    from app.models.audit import AuditLog
    from sqlalchemy import and_

    clauses = []
    if resource_type:
        clauses.append(AuditLog.resource_type == resource_type)
    if actor_id:
        clauses.append(AuditLog.actor_id == actor_id)
    if action:
        clauses.append(AuditLog.action.ilike(f"%{action}%"))

    count_stmt = select(AuditLog)
    if clauses:
        count_stmt = count_stmt.where(and_(*clauses))

    offset = (page - 1) * page_size
    stmt = (
        count_stmt
        .order_by(AuditLog.occurred_at.desc())
        .offset(offset)
        .limit(page_size)
    )
    rows = (await db.execute(stmt)).scalars().all()

    return {
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": str(r.id),
                "actor_id": str(r.actor_id) if r.actor_id else None,
                "action": r.action,
                "resource_type": r.resource_type,
                "resource_id": r.resource_id,
                "ip_address": r.ip_address,
                "occurred_at": r.occurred_at.isoformat(),
                "metadata": r.log_metadata,
            }
            for r in rows
        ],
    }
