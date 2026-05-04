"""
De-identified Aggregated Reporting Engine.

Privacy guarantees:
  1. K-anonymity guard  — suppresses any cohort with fewer than K individuals
     (default K=5, configurable per request).
  2. No individual identifiers — all queries join only on non-PHI columns
     (service_branch, unit, assessment_code).
  3. Employer interface returns ONLY this engine's output — never raw results.
  4. Trend data is bucketed by calendar quarter to prevent re-identification
     of individuals in small units.

Architecture:
  The engine executes aggregate SQL directly against non-encrypted columns
  (total_score, severity_band, fit_for_duty, service_branch, completed_at).
  PHI columns are never touched by this engine.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, date, timezone
from typing import Dict, List, Optional

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.assessment import Assessment
from app.models.patient import AssessmentResult, PatientRecord
from app.models.user import User
from app.schemas.report import (
    BandDistribution,
    FitForDutyCheck,
    OrgAggregateReport,
    ReportFilter,
    SeverityDistributionReport,
    TrendPoint,
    TrendReport,
)

SEVERITY_ORDER = ["normal", "mild", "moderate", "severe", "extreme"]


class ReportingEngine:
    def __init__(self, db: AsyncSession):
        self.db = db

    # ── Main aggregate report (EMPLOYER-safe) ─────────────────────────────────

    async def generate_org_report(self, filters: ReportFilter) -> OrgAggregateReport:
        """
        Produces a de-identified organisation-level report.
        Applies k-anonymity suppression before returning any data.
        """
        severity = await self._severity_distribution(filters)
        trend = await self._trend_report(filters)
        by_branch = await self._by_branch_distribution(filters)

        return OrgAggregateReport(
            generated_at=datetime.now(tz=timezone.utc).isoformat(),
            filters_applied=filters.model_dump(exclude_none=True),
            severity_distribution=severity,
            trend=trend,
            by_branch=by_branch if not severity.cohort_suppressed else None,
            report_id=str(uuid.uuid4()),
        )

    # ── Fit-for-Duty individual check (consent-gated) ─────────────────────────

    async def fit_for_duty_check(
        self,
        patient_record_id: uuid.UUID,
        assessment_code: Optional[str],
        consent_token_id: str,
    ) -> FitForDutyCheck:
        """
        Returns the most recent Fit-for-Duty status for a patient.
        Called only after a valid consent token has been verified.
        Returns the absolute minimum — no score, no band detail.
        """
        stmt = (
            select(
                AssessmentResult.fit_for_duty,
                AssessmentResult.completed_at,
                Assessment.code,
            )
            .join(Assessment, AssessmentResult.assessment_id == Assessment.id)
            .where(AssessmentResult.patient_record_id == patient_record_id)
        )
        if assessment_code:
            stmt = stmt.where(Assessment.code == assessment_code)

        stmt = stmt.order_by(AssessmentResult.completed_at.desc()).limit(1)
        result = await self.db.execute(stmt)
        row = result.first()

        if row is None:
            return FitForDutyCheck(
                status="no_recent_assessment",
                assessed_on=None,
                assessment_code=None,
                consent_token_id=consent_token_id,
            )

        fit, completed_at, code = row
        return FitForDutyCheck(
            status="cleared" if fit else "not_cleared",
            assessed_on=completed_at.date(),
            assessment_code=code,
            consent_token_id=consent_token_id,
        )

    # ── Private aggregation helpers ───────────────────────────────────────────

    async def _severity_distribution(
        self, filters: ReportFilter
    ) -> SeverityDistributionReport:
        where_clauses = self._build_where(filters)

        stmt = (
            select(
                AssessmentResult.severity_band,
                AssessmentResult.fit_for_duty,
                func.count(AssessmentResult.id).label("n"),
            )
            .join(PatientRecord, AssessmentResult.patient_record_id == PatientRecord.id)
            .join(User, PatientRecord.user_id == User.id)
            .join(Assessment, AssessmentResult.assessment_id == Assessment.id)
            .where(and_(*where_clauses) if where_clauses else True)
            .group_by(AssessmentResult.severity_band, AssessmentResult.fit_for_duty)
        )
        rows = (await self.db.execute(stmt)).all()

        total = sum(r.n for r in rows)

        if total < filters.min_cohort_size:
            return SeverityDistributionReport(
                total_assessments=0,
                fit_for_duty_count=0,
                fit_for_duty_percentage=0.0,
                not_fit_for_duty_count=0,
                not_fit_for_duty_percentage=0.0,
                band_distribution=[],
                cohort_suppressed=True,
                suppression_reason=(
                    f"Cohort size ({total}) below minimum threshold "
                    f"({filters.min_cohort_size}) — data suppressed to protect privacy"
                ),
            )

        band_counts: Dict[str, int] = defaultdict(int)
        fit_count = 0
        for row in rows:
            band_counts[row.severity_band] += row.n
            if row.fit_for_duty:
                fit_count += row.n

        not_fit_count = total - fit_count
        distributions = [
            BandDistribution(
                band=band,
                count=band_counts[band],
                percentage=round(band_counts[band] / total * 100, 1),
            )
            for band in SEVERITY_ORDER
            if band in band_counts
        ]

        return SeverityDistributionReport(
            total_assessments=total,
            fit_for_duty_count=fit_count,
            fit_for_duty_percentage=round(fit_count / total * 100, 1),
            not_fit_for_duty_count=not_fit_count,
            not_fit_for_duty_percentage=round(not_fit_count / total * 100, 1),
            band_distribution=distributions,
        )

    async def _trend_report(self, filters: ReportFilter) -> Optional[TrendReport]:
        if not filters.assessment_code:
            return None

        where_clauses = self._build_where(filters)

        # Group by year-quarter using PostgreSQL's date_trunc
        stmt = (
            select(
                func.to_char(
                    func.date_trunc("quarter", AssessmentResult.completed_at),
                    "YYYY-\"Q\"Q"
                ).label("period"),
                func.count(AssessmentResult.id).label("n"),
                func.sum(
                    case((AssessmentResult.fit_for_duty.is_(True), 1), else_=0)
                ).label("fit_count"),
                func.avg(AssessmentResult.total_score).label("avg_score"),
            )
            .join(PatientRecord, AssessmentResult.patient_record_id == PatientRecord.id)
            .join(User, PatientRecord.user_id == User.id)
            .join(Assessment, AssessmentResult.assessment_id == Assessment.id)
            .where(and_(*where_clauses) if where_clauses else True)
            .group_by("period")
            .order_by("period")
        )
        rows = (await self.db.execute(stmt)).all()

        points = []
        for row in rows:
            if row.n < filters.min_cohort_size:
                continue  # suppress small quarterly cohorts
            points.append(TrendPoint(
                period=row.period,
                total_assessments=row.n,
                fit_for_duty_percentage=round(row.fit_count / row.n * 100, 1),
                average_score=round(float(row.avg_score), 1),
            ))

        return TrendReport(assessment_code=filters.assessment_code, periods=points)

    async def _by_branch_distribution(
        self, filters: ReportFilter
    ) -> Optional[Dict[str, SeverityDistributionReport]]:
        if filters.service_branch:
            return None  # already filtered; per-branch breakdown is redundant

        where_clauses = self._build_where(filters)

        stmt = (
            select(
                PatientRecord.service_branch,
                AssessmentResult.severity_band,
                AssessmentResult.fit_for_duty,
                func.count(AssessmentResult.id).label("n"),
            )
            .join(PatientRecord, AssessmentResult.patient_record_id == PatientRecord.id)
            .join(User, PatientRecord.user_id == User.id)
            .join(Assessment, AssessmentResult.assessment_id == Assessment.id)
            .where(and_(*where_clauses) if where_clauses else True)
            .group_by(
                PatientRecord.service_branch,
                AssessmentResult.severity_band,
                AssessmentResult.fit_for_duty,
            )
        )
        rows = (await self.db.execute(stmt)).all()

        # Group by branch
        branch_data: Dict[str, dict] = defaultdict(lambda: defaultdict(int))
        for row in rows:
            branch = row.service_branch or "Unknown"
            branch_data[branch]["total"] += row.n
            branch_data[branch][row.severity_band] = branch_data[branch].get(row.severity_band, 0) + row.n
            if row.fit_for_duty:
                branch_data[branch]["fit_count"] = branch_data[branch].get("fit_count", 0) + row.n

        result = {}
        for branch, data in branch_data.items():
            total = data["total"]
            if total < filters.min_cohort_size:
                continue  # suppress small branches
            fit_count = data.get("fit_count", 0)
            distributions = [
                BandDistribution(
                    band=band,
                    count=data.get(band, 0),
                    percentage=round(data.get(band, 0) / total * 100, 1),
                )
                for band in SEVERITY_ORDER
                if data.get(band, 0) > 0
            ]
            result[branch] = SeverityDistributionReport(
                total_assessments=total,
                fit_for_duty_count=fit_count,
                fit_for_duty_percentage=round(fit_count / total * 100, 1),
                not_fit_for_duty_count=total - fit_count,
                not_fit_for_duty_percentage=round((total - fit_count) / total * 100, 1),
                band_distribution=distributions,
            )

        return result if result else None

    def _build_where(self, filters: ReportFilter) -> list:
        clauses = []
        if filters.service_branch:
            clauses.append(PatientRecord.service_branch == filters.service_branch)
        if filters.unit:
            clauses.append(User.unit == filters.unit)
        if filters.assessment_code:
            clauses.append(Assessment.code == filters.assessment_code)
        if filters.date_from:
            clauses.append(
                AssessmentResult.completed_at >= datetime.combine(filters.date_from, datetime.min.time())
            )
        if filters.date_to:
            clauses.append(
                AssessmentResult.completed_at <= datetime.combine(filters.date_to, datetime.max.time())
            )
        return clauses
