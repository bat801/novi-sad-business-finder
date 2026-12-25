"""Pydantic schemas for dashboard analytics built from database records."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from app.schemas.common import APIModel
from app.schemas.company import CompanySummary


class CategoryCount(APIModel):
    category: str
    label: str
    count: int


class DistrictCount(APIModel):
    district_id: int | None = None
    name: str
    count: int


class ContactCompletenessItem(APIModel):
    key: str
    label: str
    count: int
    total: int
    percentage: float


class DashboardSummary(APIModel):
    """Aggregate statistics for active (non-merged) companies and workspace activity."""

    generated_at: datetime

    total_companies: int = 0
    it_companies: int = 0
    logistics_companies: int = 0
    companies_with_email: int = 0
    companies_with_phone: int = 0
    companies_with_website: int = 0
    verified_companies: int = 0
    needs_review_companies: int = 0

    mapped_companies: int = 0
    high_quality_companies: int = 0
    medium_quality_companies: int = 0
    low_quality_companies: int = 0
    unassigned_companies: int = 0
    pending_duplicates: int = 0
    active_discovery_runs: int = 0
    import_batches_count: int = 0
    sources_count: int = 0

    companies_by_category: list[CategoryCount] = Field(default_factory=list)
    companies_by_district: list[DistrictCount] = Field(default_factory=list)
    contact_completeness: list[ContactCompletenessItem] = Field(default_factory=list)
    recent_companies: list[CompanySummary] = Field(default_factory=list)


class DiscoveryHistoryTotals(APIModel):
    runs: int = 0
    completed: int = 0
    completed_with_errors: int = 0
    failed: int = 0
    cancelled: int = 0
    active: int = 0
    discovered: int = 0
    new_companies: int = 0
    updated_companies: int = 0
    duplicates: int = 0
    ignored: int = 0
    failed_items: int = 0


class DiscoveryTimelinePoint(APIModel):
    date: str
    runs: int = 0
    completed: int = 0
    completed_with_errors: int = 0
    failed: int = 0
    cancelled: int = 0
    active: int = 0
    discovered: int = 0
    new_companies: int = 0
    updated_companies: int = 0
    duplicates: int = 0
    ignored: int = 0
    failed_items: int = 0


class DiscoveryRecentRun(APIModel):
    id: int
    run_name: str
    status: str
    selected_sources: list[str] = Field(default_factory=list)
    selected_categories: list[str] = Field(default_factory=list)
    discovered_count: int = 0
    new_company_count: int = 0
    updated_company_count: int = 0
    duplicate_count: int = 0
    ignored_count: int = 0
    failed_count: int = 0
    error_summary: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime


class DiscoveryHistory(APIModel):
    generated_at: datetime
    window_days: int
    totals: DiscoveryHistoryTotals = Field(default_factory=DiscoveryHistoryTotals)
    timeline: list[DiscoveryTimelinePoint] = Field(default_factory=list)
    recent_runs: list[DiscoveryRecentRun] = Field(default_factory=list)
