"""Service-level tests for duplicate detection, review flags and merging."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.core.errors import ConflictError
from app.models import Company, CompanySource, DuplicateCandidate, Source, VerificationHistory
from app.schemas.company import CompanyCreate
from app.services.companies import CompanyFilters, create_company, get_company_detail, list_companies
from app.services.dedup import merge_companies


def _make(session, **kwargs):
    return create_company(session, CompanyCreate(**kwargs))


def test_same_registration_number_is_auto_duplicate(db_session):
    first = _make(
        db_session,
        name="Alfa Consulting",
        registration_number="12345678",
    )
    with pytest.raises(ConflictError) as exc:
        _make(
            db_session,
            name="Potpuno Drugi Naziv",
            registration_number="1234-5678",
        )
    matches = exc.value.details["matches"]
    assert matches[0]["company_id"] == first.id
    assert matches[0]["match_type"] == "registration_number"
    assert matches[0]["auto_merge"] is True
    assert any(reason["type"] == "registration_number" for reason in matches[0]["reasons"])
    assert db_session.scalar(select(func.count()).select_from(Company)) == 1


def test_same_website_domain_is_auto_duplicate(db_session):
    first = _make(db_session, name="Alfa Consulting", website="https://www.alfa.rs")
    with pytest.raises(ConflictError) as exc:
        _make(db_session, name="Alfa Consulting Preduzece", website="http://alfa.rs/kontakt")
    matches = exc.value.details["matches"]
    assert matches[0]["company_id"] == first.id
    assert matches[0]["match_type"] == "website_domain"
    assert matches[0]["auto_merge"] is True


def test_generic_social_host_is_not_identity_signal(db_session):
    _make(db_session, name="Prva Firma", website="https://www.facebook.com/prvafirma")
    second = _make(db_session, name="Druga Firma", website="https://www.facebook.com/drugafirma")
    assert second.website_domain == "facebook.com"
    assert second.needs_review is False


def test_exact_name_alone_flags_for_review_not_auto_merge(db_session):
    first = _make(db_session, name="Delta Systems DOO")
    second = _make(db_session, name="Delta Systems d.o.o.")
    assert second.id != first.id
    assert second.needs_review is True
    assert "Delta Systems" in (second.review_reason or "")
    assert f"#{first.id}" in (second.review_reason or "")

    candidates = list(db_session.scalars(select(DuplicateCandidate)).all())
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.company_id == min(first.id, second.id)
    assert candidate.candidate_company_id == max(first.id, second.id)
    assert candidate.status == "pending"
    assert candidate.score == pytest.approx(0.55)
    assert any(reason["type"] == "name_exact" for reason in candidate.reasons)


def test_exact_name_with_shared_phone_is_auto_merge(db_session):
    first = _make(db_session, name="Epsilon Trans DOO", phones=["064 111 2233"])
    with pytest.raises(ConflictError) as exc:
        _make(db_session, name="Epsilon Trans", phones=["+381 64 111 2233"])
    matches = exc.value.details["matches"]
    assert matches[0]["company_id"] == first.id
    assert matches[0]["match_type"] == "name_and_supporting"
    assert matches[0]["auto_merge"] is True


def test_different_name_with_only_shared_phone_stays_below_review_threshold(db_session):
    _make(db_session, name="Zeta One", phones=["060 123 4567"])
    second = _make(db_session, name="Omega Two", phones=["0601234567"])
    assert second.needs_review is False
    assert db_session.scalar(select(func.count()).select_from(DuplicateCandidate)) == 0


def test_allow_duplicate_creates_flagged_company_and_candidate(db_session):
    first = _make(db_session, name="Alfa Consulting", website="https://alfa.rs")
    forced = _make(
        db_session,
        name="Alfa Consulting Preduzece",
        website="https://alfa.rs",
        allow_duplicate=True,
    )
    assert forced.id != first.id
    assert forced.needs_review is True
    candidates = list(db_session.scalars(select(DuplicateCandidate)).all())
    assert len(candidates) == 1
    assert candidates[0].company_id == min(first.id, forced.id)
    assert candidates[0].candidate_company_id == max(first.id, forced.id)
    assert candidates[0].status == "pending"


def test_merge_moves_contacts_sources_fields_and_archives_duplicate(db_session):
    primary = _make(
        db_session,
        name="Alfa IT",
        website="https://alfa.rs",
        address="Bulevar Oslobođenja 10, Novi Sad",
        latitude=45.2550,
        longitude=19.8450,
        emails=["office@alfa.rs"],
        phones=["064 111 2222"],
    )
    backup = create_company(
        db_session,
        CompanyCreate(
            name="Alfa Informacione Tehnologije",
            website="https://alfa.rs",
            description="Razvoj softvera i IT usluge.",
            address="Bulevar Oslobodjenja 10",
            latitude=45.2550,
            longitude=19.8450,
            registration_number="12345678",
            emails=["office@alfa.rs", "sales@alfa.rs"],
            phones=["064 111 2222"],
            allow_duplicate=True,
        ),
        default_source_name="CSV/JSON import",
        default_discovery_status="discovered",
    )
    assert backup.category == "it"
    assert primary.category == "uncertain"

    # Add a duplicate provenance link on the backup with the same source/url as
    # the primary so the merge has to collapse it while keeping the new source.
    manual_id = db_session.scalar(select(Source.id).where(Source.name == "Manual entry"))
    db_session.add(
        CompanySource(
            company_id=backup.id,
            source_id=manual_id,
            source_url="https://alfa.rs",
        )
    )
    db_session.commit()
    db_session.expire_all()
    primary = get_company_detail(db_session, primary.id)
    backup = get_company_detail(db_session, backup.id)
    quality_before = primary.data_quality_score
    assert len(primary.sources) == 1
    assert len(backup.sources) == 2

    merged = merge_companies(db_session, primary, backup, source="test_merge")
    db_session.commit()
    detail = get_company_detail(db_session, primary.id)

    assert merged.id == primary.id
    assert detail.description == "Razvoj softvera i IT usluge."
    assert detail.registration_number == "12345678"
    assert detail.category == "it"
    assert detail.classification_source == "rules"
    assert detail.website == "https://alfa.rs"
    assert detail.website_domain == "alfa.rs"
    assert detail.data_quality_score > quality_before

    email_values = [c.value for c in detail.contacts if c.contact_type == "email"]
    assert sorted(email_values) == ["office@alfa.rs", "sales@alfa.rs"]
    assert sum(1 for c in detail.contacts if c.contact_type == "email" and c.is_primary) == 1
    assert sum(1 for c in detail.contacts if c.contact_type == "phone" and c.is_primary) == 1
    assert len([c for c in detail.contacts if c.contact_type == "phone"]) == 1
    assert len(detail.contacts) == 3

    source_names = sorted(link.source_name for link in detail.sources)
    assert source_names == ["CSV/JSON import", "Manual entry"]
    assert len(detail.sources) == 2
    assert detail.source_count == 2

    archived = get_company_detail(db_session, backup.id)
    assert archived.merged_into_id == primary.id
    assert archived.discovery_status == "archived"
    assert archived.needs_review is False

    candidate = db_session.scalar(select(DuplicateCandidate))
    assert candidate is not None
    assert candidate.status == "merged"
    assert candidate.resolved_at is not None

    history_fields = {entry.field_name for entry in detail.verification_history}
    assert {"description", "category", "registration_number"} <= history_fields
    assert any(
        entry.field_name == "merged_into_id"
        for entry in db_session.scalars(
            select(VerificationHistory).where(VerificationHistory.company_id == backup.id)
        )
    )

    items, total, _ = list_companies(db_session, CompanyFilters())
    assert total == 1
    assert [item.id for item in items] == [primary.id]

    # Archived duplicate cannot be merged again.
    with pytest.raises(ConflictError):
        merge_companies(db_session, primary, archived, source="test_merge")
