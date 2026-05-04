"""Pydantic schemas for de-identified reporting."""
from __future__ import annotations

from datetime import date
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class ReportFilter(BaseModel):
    service_branch: Optional[str] = None
    unit: Optional[str] = None
    assessment_code: Optional[str] = None
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    # Minimum cohort size before data is released (k-anonymity guard)
    min_cohort_size: int = Field(5, ge=5)


class BandDistribution(BaseModel):
    band: str
    count: int
    percentage: float


class SeverityDistributionReport(BaseModel):
    """De-identified distribution across severity bands."""
    total_assessments: int
    fit_for_duty_count: int
    fit_for_duty_percentage: float
    not_fit_for_duty_count: int
    not_fit_for_duty_percentage: float
    band_distribution: List[BandDistribution]
    cohort_suppressed: bool = False
    suppression_reason: Optional[str] = None


class TrendPoint(BaseModel):
    period: str            # e.g. "2025-Q1"
    total_assessments: int
    fit_for_duty_percentage: float
    average_score: float


class TrendReport(BaseModel):
    assessment_code: str
    periods: List[TrendPoint]


class OrgAggregateReport(BaseModel):
    """
    The only data accessible to EMPLOYER role.
    Contains no individual identifiers.
    """
    generated_at: str
    filters_applied: Dict
    severity_distribution: SeverityDistributionReport
    trend: Optional[TrendReport] = None
    by_branch: Optional[Dict[str, SeverityDistributionReport]] = None
    report_id: str        # for auditability without exposing data source


class FitForDutyCheck(BaseModel):
    """
    Binary individual check — returned for EMPLOYER only via valid consent token.
    Contains the absolute minimum: cleared / not cleared.
    No scores, no bands, no clinical detail.
    """
    status: str              # "cleared" | "not_cleared" | "no_recent_assessment"
    assessed_on: Optional[date]
    assessment_code: Optional[str]
    consent_token_id: str    # audit reference
