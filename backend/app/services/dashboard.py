"""Dashboard analytics service.

Every statistic is computed from live database rows; nothing is hardcoded or
derived from demo data. Active companies are those not merged into another
record, matching the company directory.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Company,
    Contact,
    DiscoveryRun,
    District,
    DuplicateCandidate,
    ImportBatch,
    Source,
)
from app.models.enums import (
    ACTIVE_RUN_STATUSES,
    CATEGORY_LABELS,
    CompanyCategory,
    ContactType,
    DiscoveryRunStatus,
    DuplicateStatus,
    VerificationStatus,
)
from app.schemas.company import CompanySummary
from app.schemas.dashboard import (
    CategoryCount,
    ContactCompletenessItem,
    DashboardSummary,
    DiscoveryHistory,
    DiscoveryHistoryTotals,
    DiscoveryRecentRun,
    DiscoveryTimelinePoint,
    DistrictCount,
)
from app.services.audit import utcnow
from app.services.companies import company_list_options

HIGH_QUALITY_THRESHOLD = 75.0
MEDIUM_QUALITY_THRESHOLD = 50.0
RECENT_COMPANY_LIMIT = 5

_TIMELINE_FIELDS = (
    "runs",
    "completed",
    "completed_with_errors",
    "failed",
    "cancelled",
    "active",
    "discovered",
    "new_companies",
    "updated_companies",
    "duplicates",
    "ignored",
    "failed_items",
)


def _active_contact_exists(contact_type: str):
    """Correlated EXISTS for an active (non-invalid) contact of a given type."""
    return (
        select(Contact.id)
        .where(
            Contact.company_id == Company.id,
            Contact.contact_type == contact_type,
            Contact.verification_status != VerificationStatus.INVALID.value,
        )
        .exists()
    )


def _int(value: Any) -> int:
    return int(value or 0)


def _completeness_item(key: str, label: str, count: int, total: int) -> ContactCompletenessItem:
    percentage = round((count / total) * 100, 1) if total else 0.0
    return ContactCompletenessItem(
        key=key,
        label=label,
        count=count,
        total=total,
        percentage=percentage,
    )


def get_dashboard_summary(session: Session) -> DashboardSummary:
    email_exists = _active_contact_exists(ContactType.EMAIL.value)
    phone_exists = _active_contact_exists(ContactType.PHONE.value)
    website_contact_exists = _active_contact_exists(ContactType.WEBSITE.value)
    website_present = (
        (Company.website.isnot(None) & (Company.website != "")) | website_contact_exists
    )
    location_present = Company.latitude.isnot(None) & Company.longitude.isnot(None)
    address_present = Company.address.isnot(None) & (Company.address != "")
    any_contact = email_exists | phone_exists | website_present
    email_and_phone = email_exists & phone_exists
    active_company = Company.merged_into_id.is_(None)
    count_ids = func.count(Company.id)

    aggregate_stmt = select(
        count_ids.label("total"),
        count_ids.filter(Company.category == CompanyCategory.IT.value).label("it"),
        count_ids.filter(Company.category == CompanyCategory.LOGISTICS.value).label("logistics"),
        count_ids.filter(email_exists).label("with_email"),
        count_ids.filter(phone_exists).label("with_phone"),
        count_ids.filter(website_present).label("with_website"),
        count_ids.filter(
            Company.verification_status == VerificationStatus.VERIFIED.value
        ).label("verified"),
        count_ids.filter(Company.needs_review.is_(True)).label("needs_review"),
        count_ids.filter(location_present).label("mapped"),
        count_ids.filter(
            Company.data_quality_score >= HIGH_QUALITY_THRESHOLD
        ).label("high_quality"),
        count_ids.filter(
            (Company.data_quality_score >= MEDIUM_QUALITY_THRESHOLD)
            & (Company.data_quality_score < HIGH_QUALITY_THRESHOLD)
        ).label("medium_quality"),
        count_ids.filter(
            Company.data_quality_score < MEDIUM_QUALITY_THRESHOLD
        ).label("low_quality"),
        count_ids.filter(address_present).label("with_address"),
        count_ids.filter(any_contact).label("any_contact"),
        count_ids.filter(email_and_phone).label("email_and_phone"),
    ).where(active_company)
    aggregate = session.execute(aggregate_stmt).mappings().one()

    total = _int(aggregate["total"])
    with_email = _int(aggregate["with_email"])
    with_phone = _int(aggregate["with_phone"])
    with_website = _int(aggregate["with_website"])
    mapped = _int(aggregate["mapped"])
    with_address = _int(aggregate["with_address"])
    any_contact_count = _int(aggregate["any_contact"])
    email_and_phone_count = _int(aggregate["email_and_phone"])

    # Category breakdown: always include all four categories in a stable order.
    category_rows = session.execute(
        select(Company.category, count_ids)
        .where(active_company)
        .group_by(Company.category)
    ).all()
    category_counts = {str(category): _int(count) for category, count in category_rows}
    companies_by_category = [
        CategoryCount(
            category=category.value,
            label=CATEGORY_LABELS.get(category.value, category.value),
            count=category_counts.get(category.value, 0),
        )
        for category in CompanyCategory
    ]
    known_categories = {category.value for category in CompanyCategory}
    for category, count in sorted(category_counts.items()):
        if category not in known_categories:
            companies_by_category.append(
                CategoryCount(
                    category=category,
                    label=CATEGORY_LABELS.get(category, category),
                    count=count,
                )
            )

    # District breakdown: only districts with at least one active company.
    district_count = count_ids
    district_stmt = (
        select(District.id, District.name, district_count)
        .outerjoin(
            Company,
            (Company.district_id == District.id) & active_company,
        )
        .group_by(District.id, District.name)
        .having(district_count > 0)
        .order_by(district_count.desc(), District.name.asc())
    )
    companies_by_district = [
        DistrictCount(district_id=int(district_id), name=name, count=_int(count))
        for district_id, name, count in session.execute(district_stmt).all()
    ]

    unassigned_companies = _int(
        session.scalar(
            select(func.count(Company.id)).where(
                active_company, Company.district_id.is_(None)
            )
        )
    )
    pending_duplicates = _int(
        session.scalar(
            select(func.count(DuplicateCandidate.id)).where(
                DuplicateCandidate.status == DuplicateStatus.PENDING.value
            )
        )
    )
    active_discovery_runs = _int(
        session.scalar(
            select(func.count(DiscoveryRun.id)).where(
                DiscoveryRun.status.in_(ACTIVE_RUN_STATUSES)
            )
        )
    )
    import_batches_count = _int(
        session.scalar(select(func.count(ImportBatch.id)))
    )
    sources_count = _int(session.scalar(select(func.count(Source.id))))

    recent_rows = list(
        session.scalars(
            select(Company)
            .where(active_company)
            .options(*company_list_options())
            .order_by(Company.updated_at.desc(), Company.id.desc())
            .limit(RECENT_COMPANY_LIMIT)
        )
        .unique()
        .all()
    )
    recent_companies = [CompanySummary.model_validate(company) for company in recent_rows]

    contact_completeness = [
        _completeness_item("email", "Email", with_email, total),
        _completeness_item("phone", "Phone", with_phone, total),
        _completeness_item("website", "Website", with_website, total),
        _completeness_item("address", "Street address", with_address, total),
        _completeness_item("location", "Coordinates", mapped, total),
        _completeness_item("any_contact", "Any contact channel", any_contact_count, total),
        _completeness_item("email_and_phone", "Email and phone", email_and_phone_count, total),
    ]

    return DashboardSummary(
        generated_at=utcnow(),
        total_companies=total,
        it_companies=_int(aggregate["it"]),
        logistics_companies=_int(aggregate["logistics"]),
        companies_with_email=with_email,
        companies_with_phone=with_phone,
        companies_with_website=with_website,
        verified_companies=_int(aggregate["verified"]),
        needs_review_companies=_int(aggregate["needs_review"]),
        mapped_companies=mapped,
        high_quality_companies=_int(aggregate["high_quality"]),
        medium_quality_companies=_int(aggregate["medium_quality"]),
        low_quality_companies=_int(aggregate["low_quality"]),
        unassigned_companies=unassigned_companies,
        pending_duplicates=pending_duplicates,
        active_discovery_runs=active_discovery_runs,
        import_batches_count=import_batches_count,
        sources_count=sources_count,
        companies_by_category=companies_by_category,
        companies_by_district=companies_by_district,
        contact_completeness=contact_completeness,
        recent_companies=recent_companies,
    )


def get_discovery_history(session: Session, *, days: int = 30, limit: int = 10) -> DiscoveryHistory:
    """Discovery run totals, daily timeline and recent runs within the window."""
    now = utcnow()
    cutoff = now - timedelta(days=days)

    day_expr = func.to_char(func.timezone("UTC", DiscoveryRun.created_at), "YYYY-MM-DD")
    count_ids = func.count(DiscoveryRun.id)
    status = DiscoveryRun.status

    def status_count(value: str):
        return count_ids.filter(status == value)

    timeline_stmt = (
        select(
            day_expr.label("date"),
            count_ids.label("runs"),
            status_count(DiscoveryRunStatus.COMPLETED.value).label("completed"),
            status_count(DiscoveryRunStatus.COMPLETED_WITH_ERRORS.value).label(
                "completed_with_errors"
            ),
            status_count(DiscoveryRunStatus.FAILED.value).label("failed"),
            status_count(DiscoveryRunStatus.CANCELLED.value).label("cancelled"),
            count_ids.filter(status.in_(ACTIVE_RUN_STATUSES)).label("active"),
            func.coalesce(func.sum(DiscoveryRun.discovered_count), 0).label("discovered"),
            func.coalesce(func.sum(DiscoveryRun.new_company_count), 0).label("new_companies"),
            func.coalesce(func.sum(DiscoveryRun.updated_company_count), 0).label(
                "updated_companies"
            ),
            func.coalesce(func.sum(DiscoveryRun.duplicate_count), 0).label("duplicates"),
            func.coalesce(func.sum(DiscoveryRun.ignored_count), 0).label("ignored"),
            func.coalesce(func.sum(DiscoveryRun.failed_count), 0).label("failed_items"),
        )
        .where(DiscoveryRun.created_at >= cutoff)
        .group_by(day_expr)
        .order_by(day_expr.asc())
    )

    timeline: list[DiscoveryTimelinePoint] = []
    totals = {field: 0 for field in _TIMELINE_FIELDS}
    for row in session.execute(timeline_stmt).mappings().all():
        values = {field: _int(row[field]) for field in _TIMELINE_FIELDS}
        point = DiscoveryTimelinePoint(date=str(row["date"]), **values)
        timeline.append(point)
        for field in _TIMELINE_FIELDS:
            totals[field] += values[field]

    recent_rows = list(
        session.scalars(
            select(DiscoveryRun)
            .where(DiscoveryRun.created_at >= cutoff)
            .order_by(DiscoveryRun.created_at.desc(), DiscoveryRun.id.desc())
            .limit(limit)
        ).all()
    )
    recent_runs = [
        DiscoveryRecentRun(
            id=run.id,
            run_name=run.run_name,
            status=run.status,
            selected_sources=list(run.selected_sources or []),
            selected_categories=list(run.selected_categories or []),
            discovered_count=run.discovered_count,
            new_company_count=run.new_company_count,
            updated_company_count=run.updated_company_count,
            duplicate_count=run.duplicate_count,
            ignored_count=run.ignored_count,
            failed_count=run.failed_count,
            error_summary=run.error_summary,
            started_at=run.started_at,
            completed_at=run.completed_at,
            created_at=run.created_at,
        )
        for run in recent_rows
    ]

    return DiscoveryHistory(
        generated_at=now,
        window_days=days,
        totals=DiscoveryHistoryTotals(**totals),
        timeline=timeline,
        recent_runs=recent_runs,
    )
