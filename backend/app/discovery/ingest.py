"""Ingestion of normalized discovery records.

Handles per-record classification, duplicate detection, creation or safe
enrichment of existing companies, contact insertion and source attribution.
Every call works inside one database transaction/session owned by the engine,
so a bad record can be rolled back without affecting the rest of the run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.core.errors import ValidationError
from app.discovery.base import DiscoveredRecord
from app.models import Company, CompanySource, Contact, Source
from app.models.enums import (
    CompanyCategory,
    ContactType,
    DiscoveryStatus,
    LocationAccuracy,
    VerificationStatus,
)
from app.schemas.company import CompanyCreate, ContactCreate
from app.services.audit import record_history, utcnow
from app.services.classification import ClassificationResult, classify
from app.services.companies import create_company
from app.services.dedup import (
    POSSIBLE_REVIEW_THRESHOLD,
    DuplicateMatch,
    find_duplicate_matches,
    flag_duplicate_candidate,
)
from app.services.geo import (
    assign_district_by_coordinates,
    clear_company_location,
    set_company_location,
    validate_coordinates,
)
from app.services.normalization import (
    clean_text,
    extract_domain,
    normalize_contact,
    normalize_registration_number,
    normalize_tax_number,
    normalize_website,
)
from app.services.quality import refresh_company_quality

UNCERTAIN_REVIEW_REASON = "Category classification is uncertain and needs manual review"

LOCATION_ACCURACY_VALUES = {item.value for item in LocationAccuracy}
CONTACT_TYPE_VALUES = {item.value for item in ContactType}
TARGET_CATEGORIES = {CompanyCategory.IT.value, CompanyCategory.LOGISTICS.value}
ACCURACY_RANK: dict[str, int] = {
    LocationAccuracy.UNKNOWN.value: 0,
    LocationAccuracy.APPROXIMATE.value: 1,
    LocationAccuracy.STREET.value: 2,
    LocationAccuracy.BUILDING.value: 3,
    LocationAccuracy.EXACT.value: 3,
}


@dataclass
class NormalizedContact:
    contact_type: str
    value: str
    normalized_value: str
    source_url: str | None = None


@dataclass
class PreparedRecord:
    name: str
    description: str | None
    website: str | None
    website_domain: str | None
    address: str | None
    city: str
    registration_number: str | None
    tax_number: str | None
    latitude: float | None
    longitude: float | None
    location_accuracy: str
    source_record_id: str | None
    source_url: str | None
    raw_data: dict[str, Any]
    tags: dict[str, Any]
    classification: ClassificationResult
    contacts: list[NormalizedContact]
    warnings: list[str]


@dataclass
class IngestOutcome:
    company_id: int
    action: str  # "created" | "updated"
    is_new: bool
    duplicate_flagged: bool = False
    warnings: list[str] = field(default_factory=list)


def _classify_record(record: DiscoveredRecord, name: str, description: str | None, adapter_id: str) -> ClassificationResult:
    hint = (record.category_hint or "").strip().lower() or None
    if hint in TARGET_CATEGORIES:
        reason = clean_text(record.category_hint_reason, max_length=500) or (
            f"Classified by structured {adapter_id} source data"
        )
        return ClassificationResult(
            category=hint,
            confidence=0.85,
            signals=[
                {
                    "kind": "source_classification",
                    "source": adapter_id,
                    "category": hint,
                    "value": reason,
                    "weight": 1.0,
                }
            ],
            source=adapter_id,
        )
    return classify(
        name=name,
        description=description,
        tags=dict(record.tags) if record.tags else None,
        extra_texts=list(record.extra_texts) if record.extra_texts else None,
    )


def _prepare_contacts(
    record: DiscoveredRecord, source_url: str | None, warnings: list[str]
) -> list[NormalizedContact]:
    prepared: list[NormalizedContact] = []
    seen: set[tuple[str, str]] = set()
    for raw_contact in record.contacts or []:
        contact_type = str(raw_contact.contact_type or "").strip().lower()
        if contact_type not in CONTACT_TYPE_VALUES:
            warnings.append(f"Skipped unsupported contact type '{contact_type or 'unknown'}'")
            continue
        normalized = normalize_contact(contact_type, raw_contact.value)
        if normalized is None:
            warnings.append(f"Skipped invalid {contact_type} contact value")
            continue
        value, normalized_value = normalized
        key = (contact_type, normalized_value)
        if key in seen:
            continue
        seen.add(key)
        prepared.append(
            NormalizedContact(
                contact_type=contact_type,
                value=value,
                normalized_value=normalized_value,
                source_url=clean_text(raw_contact.source_url, max_length=1000) or source_url,
            )
        )
    return prepared


def _prepare_record(record: DiscoveredRecord, adapter_id: str) -> PreparedRecord:
    warnings: list[str] = []
    name = clean_text(record.name, max_length=500)
    if not name:
        raise ValidationError("Discovery record has no company name")
    description = clean_text(record.description, max_length=10000, multiline=True)

    website: str | None = None
    raw_website = clean_text(record.website, max_length=1000)
    if raw_website:
        website = normalize_website(raw_website)
        if website is None:
            warnings.append("Ignored invalid website URL")
    website_domain = extract_domain(website) if website else None

    latitude: float | None = None
    longitude: float | None = None
    if record.latitude is not None or record.longitude is not None:
        try:
            coords = validate_coordinates(record.latitude, record.longitude)
        except ValidationError:
            warnings.append("Ignored invalid or incomplete coordinates")
            coords = None
        if coords is not None:
            latitude, longitude = coords

    accuracy = (record.location_accuracy or LocationAccuracy.UNKNOWN.value).strip().lower()
    if accuracy not in LOCATION_ACCURACY_VALUES:
        warnings.append(f"Ignored unsupported location accuracy '{accuracy or 'unknown'}'")
        accuracy = LocationAccuracy.UNKNOWN.value
    if latitude is None or longitude is None:
        accuracy = LocationAccuracy.UNKNOWN.value

    source_record_id = clean_text(record.source_record_id, max_length=255)
    source_url = clean_text(record.source_url, max_length=1000)
    raw_data: dict[str, Any] = dict(record.raw_data) if isinstance(record.raw_data, dict) else {}
    city = clean_text(record.city, max_length=200) or get_settings().target_city

    classification = _classify_record(record, name, description, adapter_id)
    contacts = _prepare_contacts(record, source_url, warnings)
    return PreparedRecord(
        name=name,
        description=description,
        website=website,
        website_domain=website_domain,
        address=clean_text(record.address, max_length=1000),
        city=city,
        registration_number=normalize_registration_number(record.registration_number),
        tax_number=normalize_tax_number(record.tax_number),
        latitude=latitude,
        longitude=longitude,
        location_accuracy=accuracy,
        source_record_id=source_record_id,
        source_url=source_url,
        raw_data=raw_data,
        tags=dict(record.tags) if isinstance(record.tags, dict) else {},
        classification=classification,
        contacts=contacts,
        warnings=warnings,
    )


def _load_company(session: Session, company_id: int) -> Company | None:
    return session.scalar(
        select(Company)
        .where(Company.id == company_id)
        .options(selectinload(Company.contacts), selectinload(Company.sources))
        .execution_options(populate_existing=True)
    )


def _find_source_link(
    session: Session, source_id: int, source_record_id: str | None
) -> tuple[CompanySource | None, Company | None]:
    if not source_record_id:
        return None, None
    links = list(
        session.scalars(
            select(CompanySource)
            .options(selectinload(CompanySource.company))
            .where(
                CompanySource.source_id == source_id,
                CompanySource.source_record_id == source_record_id,
            )
            .order_by(CompanySource.id.asc())
            .limit(5)
        ).all()
    )
    for link in links:
        company = link.company
        if company is not None and company.merged_into_id is None:
            return link, company
    for link in links:
        company = link.company
        if company is not None and company.merged_into_id is not None:
            canonical = session.get(Company, company.merged_into_id)
            if canonical is not None and canonical.merged_into_id is None:
                return link, canonical
    return None, None


def _touch_source_link(
    session: Session,
    company: Company,
    source: Source,
    prepared: PreparedRecord,
    existing_link: CompanySource | None,
) -> None:
    """Ensure the company has a source link for this record and refresh last_seen_at."""
    now = utcnow()
    link: CompanySource | None = existing_link
    if link is not None and link.company_id != company.id:
        # The record was previously seen on an archived (merged) company; attach
        # this source record to the canonical company as a new link.
        link = None
    if link is None and prepared.source_record_id:
        link = session.scalar(
            select(CompanySource).where(
                CompanySource.company_id == company.id,
                CompanySource.source_id == source.id,
                CompanySource.source_record_id == prepared.source_record_id,
            )
        )
    if link is None:
        link = CompanySource(
            source_id=source.id,
            source_record_id=prepared.source_record_id,
            source_url=prepared.source_url or source.source_url,
            raw_data_reference=prepared.raw_data,
            last_seen_at=now,
        )
        company.sources.append(link)
        session.add(link)
    else:
        link.last_seen_at = now
        link.raw_data_reference = prepared.raw_data
        if prepared.source_url:
            link.source_url = prepared.source_url
        elif link.source_url is None:
            link.source_url = source.source_url


def _apply_enrichment(
    session: Session,
    company: Company,
    prepared: PreparedRecord,
    *,
    adapter_id: str,
    source: Source,
    refresh: bool = False,
) -> None:
    """Fill missing non-manual fields and contacts.

    Cross-source auto-merges are conservative (fill missing / upgrade only).
    A same-source re-discovery (``refresh=True``) also refreshes changed
    non-manual scalar fields and coordinates, with history entries.
    Never overwrite manual data.
    """
    history_source = f"discovery:{adapter_id}"
    manual = set(company.manual_fields or [])
    now = utcnow()
    address_changed = False

    def fill_field(field_name: str, current: Any, incoming: Any, *, multiline: bool = False) -> None:
        if incoming is None or incoming == "":
            return
        if field_name in manual:
            return
        if current is not None and current != "" and not refresh:
            return
        if current == incoming:
            return
        setattr(company, field_name, incoming)
        record_history(
            session,
            company,
            field_name,
            current,
            incoming,
            source=history_source,
            note=(
                f"Updated from {source.name} discovery"
                if refresh and current not in (None, "")
                else f"Filled from {source.name} discovery"
            ),
        )

    fill_field("description", company.description, prepared.description, multiline=True)
    fill_field("registration_number", company.registration_number, prepared.registration_number)
    fill_field("tax_number", company.tax_number, prepared.tax_number)
    old_address = company.address
    fill_field("address", company.address, prepared.address)
    address_changed = company.address != old_address
    if not company.website and prepared.website and "website" not in manual:
        old_website = company.website
        company.website = prepared.website
        company.website_domain = prepared.website_domain
        record_history(
            session,
            company,
            "website",
            old_website,
            prepared.website,
            source=history_source,
            note=f"Filled from {source.name} discovery",
        )
    elif (
        refresh
        and prepared.website
        and "website" not in manual
        and company.website != prepared.website
    ):
        old_website = company.website
        company.website = prepared.website
        company.website_domain = prepared.website_domain
        record_history(
            session,
            company,
            "website",
            old_website,
            prepared.website,
            source=history_source,
            note=f"Updated from {source.name} discovery",
        )

    # Category: fill or upgrade uncertain categories, never override manual.
    incoming_category = prepared.classification.category
    if "category" not in manual:
        should_update_category = (
            company.category not in TARGET_CATEGORIES
            and incoming_category in TARGET_CATEGORIES
        )
        if refresh and company.category != incoming_category:
            should_update_category = (
                incoming_category in TARGET_CATEGORIES
                or company.category not in TARGET_CATEGORIES
            )
        if should_update_category and company.category != incoming_category:
            old_category = company.category
            company.category = incoming_category
            company.classification_confidence = prepared.classification.confidence
            company.classification_source = prepared.classification.source
            company.classification_signals = prepared.classification.signals
            record_history(
                session,
                company,
                "category",
                old_category,
                incoming_category,
                source=history_source,
                note=f"Updated from {source.name} discovery classification",
            )

    # Location: fill when missing, improve when stronger, or refresh same-source.
    location_manual = bool(
        {"location", "latitude", "longitude", "location_accuracy", "location_source"} & manual
    ) or company.location_source == "manual"
    if (
        not location_manual
        and prepared.latitude is not None
        and prepared.longitude is not None
    ):
        has_location = company.latitude is not None and company.longitude is not None
        incoming_rank = ACCURACY_RANK.get(prepared.location_accuracy, 0)
        current_rank = (
            ACCURACY_RANK.get(company.location_accuracy or LocationAccuracy.UNKNOWN.value, 0)
            if has_location
            else -1
        )
        same_coords = (
            has_location
            and round(company.latitude or 0.0, 7) == round(prepared.latitude, 7)
            and round(company.longitude or 0.0, 7) == round(prepared.longitude, 7)
        )
        same_accuracy = (
            has_location
            and (company.location_accuracy or LocationAccuracy.UNKNOWN.value)
            == prepared.location_accuracy
        )
        should_update_location = False
        if not has_location or incoming_rank > current_rank:
            should_update_location = True
        elif refresh and (not same_coords or not same_accuracy):
            should_update_location = True
        if should_update_location:
            old_value = (
                f"{company.latitude},{company.longitude} ({company.location_accuracy})"
                if has_location
                else None
            )
            location_source = f"discovery:{adapter_id}"
            set_company_location(
                company,
                prepared.latitude,
                prepared.longitude,
                accuracy=prepared.location_accuracy,
                source=location_source,
            )
            assign_district_by_coordinates(session, company)
            if not has_location:
                location_note = f"Location filled from {source.name} discovery"
            elif refresh:
                location_note = f"Location updated from {source.name} discovery"
            else:
                location_note = f"Location accuracy improved from {source.name} discovery"
            record_history(
                session,
                company,
                "location",
                old_value,
                f"{company.latitude},{company.longitude} ({prepared.location_accuracy})",
                source=history_source,
                note=location_note,
            )
    elif refresh and address_changed and not location_manual:
        # A same-source refresh changed the address and supplied no coordinates;
        # coordinates previously obtained from the geocoder are now stale.
        company.normalized_address = None
        company.geocoding_provider = None
        company.geocoded_at = None
        if (
            (company.location_source or "").startswith("geocoder:")
            and company.latitude is not None
            and company.longitude is not None
        ):
            old_location = f"{company.latitude},{company.longitude}"
            clear_company_location(company)
            record_history(
                session,
                company,
                "location",
                old_location,
                None,
                source=history_source,
                note=f"Cleared stale geocoded location after address update from {source.name}",
            )

    # Contacts: add only missing normalized values, keeping original provenance.
    existing_keys = {
        (contact.contact_type, contact.normalized_value) for contact in company.contacts
    }
    primary_types = {
        contact.contact_type
        for contact in company.contacts
        if contact.is_primary and contact.verification_status != VerificationStatus.INVALID.value
    }
    for spec in prepared.contacts:
        key = (spec.contact_type, spec.normalized_value)
        if key in existing_keys:
            continue
        is_primary = spec.contact_type not in primary_types
        contact = Contact(
            contact_type=spec.contact_type,
            value=spec.value,
            normalized_value=spec.normalized_value,
            is_primary=is_primary,
            verification_status=VerificationStatus.DISCOVERED.value,
            source_id=source.id,
            source_url=spec.source_url or prepared.source_url or source.source_url,
        )
        company.contacts.append(contact)
        session.add(contact)
        existing_keys.add(key)
        if is_primary:
            primary_types.add(spec.contact_type)

    company.last_discovered_at = now
    refresh_company_quality(company)


def _possible_review_matches(matches: list[DuplicateMatch]) -> list[DuplicateMatch]:
    return [
        match
        for match in matches
        if not match.auto_merge and match.score >= POSSIBLE_REVIEW_THRESHOLD
    ]


def ingest_record(
    session: Session,
    *,
    record: DiscoveredRecord,
    adapter_id: str,
    source: Source,
) -> IngestOutcome:
    """Ingest one normalized record with classification, dedup, enrichment and provenance."""
    prepared = _prepare_record(record, adapter_id)
    warnings = list(prepared.warnings)

    # 1. Same source record already attributed to a company -> enrich it.
    existing_link, linked_company = _find_source_link(
        session, source.id, prepared.source_record_id
    )
    if existing_link is not None and linked_company is not None:
        company = _load_company(session, linked_company.id)
        if company is not None:
            _touch_source_link(session, company, source, prepared, existing_link)
            _apply_enrichment(
                session,
                company,
                prepared,
                adapter_id=adapter_id,
                source=source,
                refresh=True,
            )
            session.commit()
            return IngestOutcome(
                company_id=company.id,
                action="updated",
                is_new=False,
                duplicate_flagged=False,
                warnings=warnings,
            )

    phones = [
        contact.normalized_value
        for contact in prepared.contacts
        if contact.contact_type == ContactType.PHONE.value
    ]
    emails = [
        contact.normalized_value
        for contact in prepared.contacts
        if contact.contact_type == ContactType.EMAIL.value
    ]
    matches = find_duplicate_matches(
        session,
        name=prepared.name,
        website=prepared.website,
        registration_number=prepared.registration_number,
        address=prepared.address,
        city=prepared.city,
        latitude=prepared.latitude,
        longitude=prepared.longitude,
        phones=phones,
        emails=emails,
    )

    # 2. Strong (auto-merge) duplicate -> enrich the existing canonical company
    #    and attribute this source record to it instead of creating a duplicate.
    auto_matches = [match for match in matches if match.auto_merge]
    if auto_matches:
        best = auto_matches[0]
        company = _load_company(session, best.company.id)
        if company is not None:
            _touch_source_link(session, company, source, prepared, None)
            _apply_enrichment(session, company, prepared, adapter_id=adapter_id, source=source)
            session.commit()
            return IngestOutcome(
                company_id=company.id,
                action="updated",
                is_new=False,
                duplicate_flagged=False,
                warnings=warnings,
            )

    # 3. Otherwise create a new discovered company.
    possible_matches = _possible_review_matches(matches)
    contact_payload = [
        ContactCreate(
            contact_type=ContactType(contact.contact_type),
            value=contact.value,
            is_primary=False,
            verification_status=VerificationStatus.DISCOVERED,
            source_url=contact.source_url,
        )
        for contact in prepared.contacts
    ]
    payload = CompanyCreate(
        name=prepared.name,
        description=prepared.description,
        website=prepared.website,
        address=prepared.address,
        city=prepared.city,
        registration_number=prepared.registration_number,
        tax_number=prepared.tax_number,
        latitude=prepared.latitude,
        longitude=prepared.longitude,
        location_accuracy=(
            LocationAccuracy(prepared.location_accuracy)
            if prepared.latitude is not None and prepared.longitude is not None
            else None
        ),
        verification_status=VerificationStatus.DISCOVERED,
        discovery_status=DiscoveryStatus.DISCOVERED,
        contacts=contact_payload,
        source_id=source.id,
        allow_duplicate=True,
    )
    company = create_company(
        session,
        payload,
        default_source_name=source.name,
        default_discovery_status=DiscoveryStatus.DISCOVERED.value,
        source_url=prepared.source_url or source.source_url,
        source_record_id=prepared.source_record_id,
        raw_data=prepared.raw_data,
        classification=prepared.classification,
        mark_manual_fields=False,
        location_source=f"discovery:{adapter_id}",
    )

    history_source = f"discovery:{adapter_id}"
    duplicate_flagged = bool(possible_matches)
    if possible_matches and not company.needs_review:
        # Fallback safety net: flag possible duplicates even if create_company's
        # internal duplicate pass saw slightly different candidate ordering.
        company.needs_review = True
        descriptions = ", ".join(
            f"#{match.company.id} {match.company.name} ({match.score:.2f})"
            for match in possible_matches[:3]
        )
        company.review_reason = f"Possible duplicate of company {descriptions}"
        for match in possible_matches:
            flag_duplicate_candidate(
                session, company.id, match.company.id, match.score, match.reasons
            )

    if prepared.classification.category == CompanyCategory.UNCERTAIN.value:
        old_flag = company.needs_review
        if not company.needs_review:
            company.needs_review = True
            company.review_reason = UNCERTAIN_REVIEW_REASON
        elif company.review_reason and UNCERTAIN_REVIEW_REASON not in company.review_reason:
            company.review_reason = f"{company.review_reason}; {UNCERTAIN_REVIEW_REASON}"
        record_history(
            session,
            company,
            "needs_review",
            "false" if not old_flag else (company.review_reason or "flagged"),
            company.review_reason or UNCERTAIN_REVIEW_REASON,
            source=history_source,
            note="Category classification is uncertain and needs manual review",
        )

    session.commit()
    return IngestOutcome(
        company_id=company.id,
        action="created",
        is_new=True,
        duplicate_flagged=duplicate_flagged,
        warnings=warnings,
    )
