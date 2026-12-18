"""Unit tests for quality scoring and verification upgrade rules."""

from datetime import datetime, timezone

from app.models import Company, CompanySource, Contact, Source
from app.models.enums import (
    CompanyCategory,
    ContactType,
    DiscoveryStatus,
    LocationAccuracy,
    ReliabilityLevel,
    VerificationStatus,
)
from app.services.quality import (
    QUALITY_NOTE,
    compute_quality,
    refresh_company_quality,
    verification_upgrade_allowed,
)


def _source(source_id: int) -> Source:
    return Source(
        id=source_id,
        name=f"Source {source_id}",
        source_type="manual",
        reliability_level=ReliabilityLevel.HIGH.value,
    )


def test_complete_company_scores_high_and_breakdown_sums():
    company = Company(
        name="Primer DOO",
        normalized_name="primer",
        category=CompanyCategory.IT.value,
        website="https://primer.rs",
        website_domain="primer.rs",
        address="Bulevar Oslobođenja 12, Novi Sad",
        city="Novi Sad",
        latitude=45.2551,
        longitude=19.8452,
        location_accuracy=LocationAccuracy.EXACT.value,
        location_source="test",
        discovery_status=DiscoveryStatus.DISCOVERED.value,
        last_discovered_at=datetime.now(timezone.utc),
    )
    company.contacts = [
        Contact(
            contact_type=ContactType.EMAIL.value,
            value="office@primer.rs",
            normalized_value="office@primer.rs",
            verification_status=VerificationStatus.VERIFIED.value,
        ),
        Contact(
            contact_type=ContactType.PHONE.value,
            value="+381211234567",
            normalized_value="+381211234567",
            verification_status=VerificationStatus.VERIFIED.value,
        ),
    ]
    company.sources = [
        CompanySource(source_id=1, source=_source(1)),
        CompanySource(source_id=2, source=_source(2)),
        CompanySource(source_id=3, source=_source(3)),
    ]

    score, breakdown = compute_quality(company)
    assert score == 100.0
    components = breakdown["components"]
    assert round(sum(c["earned"] for c in components), 1) == score
    assert sum(c["max"] for c in components) == 100
    assert breakdown["note"] == QUALITY_NOTE
    by_key = {c["key"]: c for c in components}
    assert by_key["category"]["earned"] == 15
    assert by_key["website"]["earned"] == 10
    assert by_key["email"]["earned"] == 15
    assert by_key["phone"]["earned"] == 10
    assert by_key["location"]["earned"] == 15
    assert by_key["sources"]["earned"] == 10
    assert by_key["recency"]["earned"] == 5


def test_minimal_company_scores_low():
    company = Company(
        name="Minimal",
        normalized_name="minimal",
        category=CompanyCategory.UNCERTAIN.value,
    )
    company.contacts = []
    company.sources = [CompanySource(source_id=1, source=_source(1))]

    score, breakdown = compute_quality(company)
    assert 15 <= score <= 25
    assert breakdown["components"][1]["earned"] == 5  # uncertain category
    assert refresh_company_quality(company) == score
    assert company.data_quality_breakdown["total"] == score


def test_invalid_contacts_earn_no_points():
    company = Company(
        name="Invalid contacts",
        normalized_name="invalid contacts",
        category=CompanyCategory.LOGISTICS.value,
    )
    company.contacts = [
        Contact(
            contact_type=ContactType.EMAIL.value,
            value="bad@example.com",
            normalized_value="bad@example.com",
            verification_status=VerificationStatus.INVALID.value,
        ),
        Contact(
            contact_type=ContactType.PHONE.value,
            value="+381641234567",
            normalized_value="+381641234567",
            verification_status=VerificationStatus.INVALID.value,
        ),
    ]
    company.sources = []
    score, breakdown = compute_quality(company)
    by_key = {c["key"]: c for c in breakdown["components"]}
    assert by_key["email"]["earned"] == 0
    assert by_key["phone"]["earned"] == 0
    assert by_key["sources"]["earned"] == 0
    assert score < 60


def test_automatic_status_upgrades_only():
    assert verification_upgrade_allowed("discovered", "source_confirmed")
    assert verification_upgrade_allowed("unverified", "discovered")
    assert not verification_upgrade_allowed("source_confirmed", "discovered")
    assert not verification_upgrade_allowed("discovered", "discovered")
    assert not verification_upgrade_allowed("verified", "verified")
    assert not verification_upgrade_allowed("verified", "source_confirmed")
    assert not verification_upgrade_allowed("invalid", "verified")
    assert not verification_upgrade_allowed("discovered", None)
    assert verification_upgrade_allowed(None, "unverified")
