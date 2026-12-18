"""Transparent data quality scoring and recomputation helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.models.company import Company
from app.models.enums import (
    HUMAN_VERIFICATION_STATUSES,
    VERIFICATION_RANK,
    CompanyCategory,
    ContactType,
    LocationAccuracy,
    VerificationStatus,
)

QUALITY_NOTE = (
    "The quality score reflects completeness, accuracy signals and source coverage. "
    "It is not proof that a company or its contacts have been independently verified."
)

EMAIL_STATUS_POINTS = {
    VerificationStatus.VERIFIED.value: 15,
    VerificationStatus.PARTIALLY_VERIFIED.value: 14,
    VerificationStatus.SOURCE_CONFIRMED.value: 12,
    VerificationStatus.DISCOVERED.value: 9,
    VerificationStatus.UNVERIFIED.value: 5,
    VerificationStatus.NEEDS_REVIEW.value: 3,
    VerificationStatus.INVALID.value: 0,
}
PHONE_STATUS_POINTS = {
    VerificationStatus.VERIFIED.value: 10,
    VerificationStatus.PARTIALLY_VERIFIED.value: 9,
    VerificationStatus.SOURCE_CONFIRMED.value: 8,
    VerificationStatus.DISCOVERED.value: 6,
    VerificationStatus.UNVERIFIED.value: 3,
    VerificationStatus.NEEDS_REVIEW.value: 2,
    VerificationStatus.INVALID.value: 0,
}
LOCATION_POINTS = {
    LocationAccuracy.EXACT.value: 15,
    LocationAccuracy.BUILDING.value: 15,
    LocationAccuracy.STREET.value: 8,
    LocationAccuracy.APPROXIMATE.value: 3,
    LocationAccuracy.UNKNOWN.value: 0,
}


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _status_points(contact_type: str, statuses: list[str]) -> tuple[int, str]:
    points_map = EMAIL_STATUS_POINTS if contact_type == ContactType.EMAIL.value else PHONE_STATUS_POINTS
    if not statuses:
        return 0, "No active contact of this type"
    best_status = max(statuses, key=lambda status: points_map.get(status, 0))
    return points_map.get(best_status, 0), f"Best status: {best_status}"


def compute_quality(company: Company) -> tuple[float, dict[str, Any]]:
    components: list[dict[str, Any]] = []

    def add(key: str, label: str, earned: float, max_points: float, detail: str) -> None:
        components.append(
            {
                "key": key,
                "label": label,
                "earned": round(float(earned), 2),
                "max": max_points,
                "detail": detail,
            }
        )

    # Name (10)
    name_ok = bool(company.name and len(company.name.strip()) >= 2)
    add("name", "Valid company name", 10 if name_ok else 0, 10, "Name present" if name_ok else "Missing name")

    # Category (15)
    if company.category in {CompanyCategory.IT.value, CompanyCategory.LOGISTICS.value}:
        add("category", "Target category", 15, 15, f"Classified as {company.category}")
    elif company.category == CompanyCategory.UNCERTAIN.value:
        add("category", "Target category", 5, 15, "Category is uncertain and needs review")
    else:
        add("category", "Target category", 0, 15, "Outside target categories")

    # Website (10)
    website_ok = bool(company.website and company.website_domain)
    add("website", "Official website", 10 if website_ok else 0, 10, company.website or "No website")

    contacts = list(company.contacts or [])
    active = [c for c in contacts if c.verification_status != VerificationStatus.INVALID.value]

    email_statuses = [c.verification_status for c in active if c.contact_type == ContactType.EMAIL.value]
    email_points, email_detail = _status_points(ContactType.EMAIL.value, email_statuses)
    add("email", "Business email", email_points, 15, email_detail)

    phone_statuses = [c.verification_status for c in active if c.contact_type == ContactType.PHONE.value]
    phone_points, phone_detail = _status_points(ContactType.PHONE.value, phone_statuses)
    add("phone", "Business phone", phone_points, 10, phone_detail)

    # Address (10)
    address = (company.address or "").strip()
    if len(address) >= 8 and any(ch.isdigit() for ch in address):
        address_points = 10
        address_detail = "Street address with number"
    elif address:
        address_points = 5
        address_detail = "Partial or street-level address"
    else:
        address_points = 0
        address_detail = "No address"
    add("address", "Address", address_points, 10, address_detail)

    # Location (15)
    accuracy = company.location_accuracy if company.latitude is not None and company.longitude is not None else LocationAccuracy.UNKNOWN.value
    location_points = LOCATION_POINTS.get(accuracy, 0)
    if company.latitude is not None and company.longitude is not None and accuracy == LocationAccuracy.UNKNOWN.value:
        location_points = 3
    add(
        "location",
        "Location accuracy",
        location_points,
        15,
        f"{accuracy} (source: {company.location_source or 'unknown'})",
    )

    # Sources (10)
    distinct_sources = {link.source_id for link in (company.sources or [])}
    source_count = len(distinct_sources)
    source_points = min(source_count, 3) * 10 / 3
    add("sources", "Source coverage", source_points, 10, f"{source_count} independent source(s)")

    # Recency (5)
    recency_ref = company.last_discovered_at or company.updated_at or company.created_at
    recency_points = 0
    recency_detail = "No collection timestamp"
    if recency_ref is not None:
        reference = _as_utc(recency_ref)
        assert reference is not None
        age_days = (datetime.now(timezone.utc) - reference).days
        if age_days <= 180:
            recency_points = 5
            recency_detail = f"Updated {age_days} day(s) ago"
        elif age_days <= 365:
            recency_points = 2
            recency_detail = f"Updated {age_days} day(s) ago"
        else:
            recency_points = 0
            recency_detail = f"Outdated ({age_days} days old)"
    add("recency", "Data recency", recency_points, 5, recency_detail)

    total = round(sum(component["earned"] for component in components), 1)
    total = max(0.0, min(100.0, total))
    breakdown = {
        "total": total,
        "components": components,
        "note": QUALITY_NOTE,
    }
    return total, breakdown


def refresh_company_quality(company: Company) -> float:
    score, breakdown = compute_quality(company)
    company.data_quality_score = score
    company.data_quality_breakdown = breakdown
    return score


def verification_upgrade_allowed(current: str | None, incoming: str | None) -> bool:
    """Automatic updates may upgrade weaker statuses, never downgrade human ones."""
    if not incoming:
        return False
    if current in HUMAN_VERIFICATION_STATUSES:
        return False
    return VERIFICATION_RANK.get(incoming, 0) > VERIFICATION_RANK.get(current or "", 0)
