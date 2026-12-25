"""Company application service: filtering, CRUD, manual edits and verification."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from fastapi import status

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.core.errors import AppError, ConflictError, NotFoundError, ValidationError
from app.models import Company, CompanySource, Contact, District, Source, VerificationHistory
from app.models.enums import (
    CATEGORY_LABELS,
    CompanyCategory,
    ContactType,
    DiscoveryStatus,
    LocationAccuracy,
    VerificationStatus,
)
from app.services.audit import mark_manual_field, record_history, utcnow
from app.services.classification import ClassificationResult, classify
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
    fold_text,
    normalize_company_name,
    normalize_contact,
    normalize_registration_number,
    normalize_tax_number,
    normalize_website,
)
from app.services.quality import refresh_company_quality
from app.schemas.company import CompanyCreate, CompanyUpdate, VerifyCompanyRequest

DEFAULT_PAGE_SIZE = 25

CATEGORY_VALUES = {item.value for item in CompanyCategory}
VERIFICATION_VALUES = {item.value for item in VerificationStatus}
LOCATION_ACCURACY_VALUES = {item.value for item in LocationAccuracy}

SORT_COLUMNS = {
    "name": Company.normalized_name,
    "quality": Company.data_quality_score,
    "data_quality_score": Company.data_quality_score,
    "created_at": Company.created_at,
    "updated_at": Company.updated_at,
    "last_discovered_at": Company.last_discovered_at,
}


@dataclass
class CompanyFilters:
    q: str | None = None
    categories: list[str] = field(default_factory=list)
    district_id: int | None = None
    source_id: int | None = None
    has_email: bool | None = None
    has_phone: bool | None = None
    has_website: bool | None = None
    has_location: bool | None = None
    verification_statuses: list[str] = field(default_factory=list)
    needs_review: bool | None = None
    min_quality: float | None = None
    max_quality: float | None = None
    discovered_from: datetime | None = None
    discovered_to: datetime | None = None
    sort_by: str = "quality"
    sort_order: str = "desc"
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def company_list_options():
    return (
        selectinload(Company.contacts).selectinload(Contact.source),
        selectinload(Company.sources).selectinload(CompanySource.source),
        selectinload(Company.district),
    )


def company_detail_options():
    return (
        *company_list_options(),
        selectinload(Company.verification_history),
    )


def build_company_conditions(filters: CompanyFilters) -> list[Any]:
    conditions: list[Any] = [Company.merged_into_id.is_(None)]

    for category in filters.categories:
        if category not in CATEGORY_VALUES:
            raise ValidationError(f"Unknown category filter: {category}")
    if filters.categories:
        conditions.append(Company.category.in_(filters.categories))

    for status_value in filters.verification_statuses:
        if status_value not in VERIFICATION_VALUES:
            raise ValidationError(f"Unknown verification_status filter: {status_value}")
    if filters.verification_statuses:
        conditions.append(Company.verification_status.in_(filters.verification_statuses))

    if filters.district_id is not None:
        conditions.append(Company.district_id == filters.district_id)
    if filters.source_id is not None:
        conditions.append(
            Company.sources.any(CompanySource.source_id == filters.source_id)
        )

    active = Contact.verification_status != VerificationStatus.INVALID.value
    if filters.has_email is not None:
        exists_email = Company.contacts.any(
            (Contact.contact_type == ContactType.EMAIL.value) & active
        )
        conditions.append(exists_email if filters.has_email else ~exists_email)
    if filters.has_phone is not None:
        exists_phone = Company.contacts.any(
            (Contact.contact_type == ContactType.PHONE.value) & active
        )
        conditions.append(exists_phone if filters.has_phone else ~exists_phone)
    if filters.has_website is not None:
        exists_website = or_(
            Company.website.isnot(None) & (Company.website != ""),
            Company.contacts.any(
                (Contact.contact_type == ContactType.WEBSITE.value) & active
            ),
        )
        conditions.append(exists_website if filters.has_website else ~exists_website)
    if filters.has_location is not None:
        has_location = Company.latitude.isnot(None) & Company.longitude.isnot(None)
        conditions.append(has_location if filters.has_location else ~has_location)
    if filters.needs_review is not None:
        conditions.append(Company.needs_review.is_(filters.needs_review))
    if filters.min_quality is not None:
        conditions.append(Company.data_quality_score >= filters.min_quality)
    if filters.max_quality is not None:
        conditions.append(Company.data_quality_score <= filters.max_quality)

    discovered_at = func.coalesce(Company.last_discovered_at, Company.created_at)
    if filters.discovered_from is not None:
        conditions.append(discovered_at >= _as_utc(filters.discovered_from))
    if filters.discovered_to is not None:
        conditions.append(discovered_at <= _as_utc(filters.discovered_to))

    if filters.q and filters.q.strip():
        terms = [term for term in filters.q.split() if term][:8]
        for term in terms:
            escaped = _escape_like(term)
            pattern = f"%{escaped}%"
            folded = fold_text(term)
            folded_pattern = f"%{_escape_like(folded)}%"
            term_conditions = [
                Company.name.ilike(pattern, escape="\\"),
                Company.address.ilike(pattern, escape="\\"),
                Company.website.ilike(pattern, escape="\\"),
                Company.description.ilike(pattern, escape="\\"),
                Company.registration_number.ilike(pattern, escape="\\"),
                Company.tax_number.ilike(pattern, escape="\\"),
                Company.normalized_name.ilike(pattern, escape="\\"),
                Company.contacts.any(
                    or_(
                        Contact.value.ilike(pattern, escape="\\"),
                        Contact.normalized_value.ilike(pattern, escape="\\"),
                    )
                ),
                Company.district.has(District.name.ilike(pattern, escape="\\")),
            ]
            if folded and folded != term.lower():
                term_conditions.append(
                    Company.normalized_name.ilike(folded_pattern, escape="\\")
                )
            conditions.append(or_(*term_conditions))

    return conditions


def company_order_by(sort_by: str, sort_order: str) -> list[Any]:
    column = SORT_COLUMNS.get(sort_by)
    if column is None:
        raise ValidationError(
            f"Unsupported sort_by '{sort_by}'. Allowed: {', '.join(sorted(SORT_COLUMNS))}"
        )
    if sort_order not in {"asc", "desc"}:
        raise ValidationError("sort_order must be 'asc' or 'desc'")
    if sort_order == "desc":
        return [column.desc().nullslast(), Company.id.desc()]
    return [column.asc().nullsfirst(), Company.id.asc()]


def get_company_entity(session: Session, company_id: int) -> Company:
    company = session.scalar(
        select(Company)
        .where(Company.id == company_id)
        .options(*company_detail_options())
        .execution_options(populate_existing=True)
    )
    if company is None:
        raise NotFoundError(f"Company {company_id} not found")
    return company


def get_company_detail(session: Session, company_id: int) -> Company:
    return get_company_entity(session, company_id)


def list_companies(session: Session, filters: CompanyFilters) -> tuple[list[Company], int, int]:
    settings = get_settings()
    page = max(1, filters.page)
    page_size = max(1, min(filters.page_size or DEFAULT_PAGE_SIZE, settings.max_page_size))

    conditions = build_company_conditions(filters)
    order_by = company_order_by(filters.sort_by, filters.sort_order)

    total = int(
        session.scalar(select(func.count()).select_from(Company).where(*conditions)) or 0
    )
    stmt = (
        select(Company)
        .where(*conditions)
        .options(*company_list_options())
        .order_by(*order_by)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list(session.scalars(stmt).unique().all())
    return items, total, page_size


def list_map_companies(
    session: Session,
    filters: CompanyFilters,
    *,
    bbox: tuple[float, float, float, float] | None = None,
    limit: int = 5000,
) -> tuple[list[Company], int, bool]:
    conditions = build_company_conditions(filters)
    conditions.append(Company.latitude.isnot(None))
    conditions.append(Company.longitude.isnot(None))
    if bbox is not None:
        min_lat, min_lon, max_lat, max_lon = bbox
        conditions.extend(
            [
                Company.latitude >= min_lat,
                Company.latitude <= max_lat,
                Company.longitude >= min_lon,
                Company.longitude <= max_lon,
            ]
        )
    total = int(
        session.scalar(select(func.count()).select_from(Company).where(*conditions)) or 0
    )
    stmt = (
        select(Company)
        .where(*conditions)
        .options(
            selectinload(Company.contacts),
            selectinload(Company.district),
        )
        .order_by(Company.data_quality_score.desc(), Company.id.asc())
        .limit(limit + 1)
    )
    items = list(session.scalars(stmt).unique().all())
    truncated = len(items) > limit
    return items[:limit], total, truncated


def _resolve_source_id(session: Session, source_id: int | None, default_name: str) -> Source:
    if source_id is not None:
        source = session.get(Source, source_id)
        if source is None:
            raise ValidationError(f"Unknown source_id: {source_id}")
        return source
    source = session.scalar(select(Source).where(Source.name == default_name))
    if source is None:
        raise AppError(
            f"Default source '{default_name}' is not seeded",
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="configuration_error",
        )
    return source


def duplicate_match_to_dict(match: DuplicateMatch) -> dict[str, Any]:
    company = match.company
    return {
        "company_id": company.id,
        "name": company.name,
        "website": company.website,
        "category": company.category,
        "score": match.score,
        "auto_merge": match.auto_merge,
        "match_type": match.match_type,
        "reasons": match.reasons,
    }


@dataclass
class _ContactSpec:
    contact_type: str
    value: str
    normalized_value: str
    is_primary: bool
    verification_status: str
    source_url: str | None = None


def _build_contact_specs(payload: CompanyCreate) -> list[_ContactSpec]:
    specs: list[_ContactSpec] = []

    def add(contact_type: str, raw_value: str | None, *, is_primary: bool, status_value: str, source_url: str | None, error_prefix: str = "Invalid") -> None:
        if raw_value is None or not str(raw_value).strip():
            return
        normalized = normalize_contact(contact_type, raw_value)
        if normalized is None:
            raise ValidationError(
                f"{error_prefix} {contact_type} value: {raw_value}",
                details={"field": contact_type, "value": raw_value},
            )
        value, norm_value = normalized
        if any(
            spec.contact_type == contact_type and spec.normalized_value == norm_value
            for spec in specs
        ):
            return
        specs.append(
            _ContactSpec(
                contact_type=contact_type,
                value=value,
                normalized_value=norm_value,
                is_primary=is_primary,
                verification_status=status_value,
                source_url=source_url,
            )
        )

    for email in payload.emails:
        add(
            ContactType.EMAIL.value,
            email,
            is_primary=False,
            status_value=VerificationStatus.UNVERIFIED.value,
            source_url=None,
            error_prefix="Invalid email address:",
        )
    for phone in payload.phones:
        add(
            ContactType.PHONE.value,
            phone,
            is_primary=False,
            status_value=VerificationStatus.UNVERIFIED.value,
            source_url=None,
            error_prefix="Invalid phone number:",
        )
    for contact in payload.contacts:
        add(
            str(contact.contact_type),
            contact.value,
            is_primary=bool(contact.is_primary),
            status_value=str(contact.verification_status),
            source_url=contact.source_url,
            error_prefix="Invalid contact",
        )

    # Exactly one primary per contact type: first explicitly-primary contact
    # wins, otherwise the first contact of that type.
    by_type: dict[str, list[_ContactSpec]] = {}
    for spec in specs:
        by_type.setdefault(spec.contact_type, []).append(spec)
    for group in by_type.values():
        explicit = next((spec for spec in group if spec.is_primary), None)
        winner = explicit or group[0]
        for spec in group:
            spec.is_primary = spec is winner
    return specs


def create_company(
    session: Session,
    payload: CompanyCreate,
    *,
    default_source_name: str = "Manual entry",
    default_discovery_status: str = DiscoveryStatus.MANUAL.value,
    source_url: str | None = None,
    source_record_id: str | None = None,
    raw_data: dict[str, Any] | None = None,
    classification: ClassificationResult | None = None,
    mark_manual_fields: bool = True,
    location_source: str | None = None,
) -> Company:
    """Create a company with normalization, classification, dedup and provenance.

    ``classification`` lets automated discovery pass a precomputed rule result
    (for example from OSM tags or an official activity code). When
    ``mark_manual_fields`` is false (discovery-created records), source-derived
    fields such as website and location are not recorded as manual edits so
    later discovery passes may fill or improve them.
    """
    settings = get_settings()
    name = clean_text(payload.name, max_length=500)
    if not name:
        raise ValidationError("Company name is required")
    normalized_name = normalize_company_name(name) or fold_text(name)
    description = clean_text(payload.description, max_length=10000, multiline=True)

    # Category / classification
    manual_fields: list[str] = []
    if payload.category is not None:
        category = str(payload.category)
        confidence: float | None = 1.0
        classification_source = "manual" if mark_manual_fields else "provided"
        signals = [
            {
                "kind": "manual" if mark_manual_fields else "provided",
                "source": "user" if mark_manual_fields else default_source_name,
                "category": category,
                "value": "category selected manually"
                if mark_manual_fields
                else "category provided with the source record",
                "weight": 1.0,
            }
        ]
        if mark_manual_fields:
            manual_fields.append("category")
    else:
        result = classification or classify(name=name, description=description)
        category = result.category
        confidence = result.confidence
        classification_source = result.source
        signals = result.signals

    # Website
    website: str | None = None
    website_domain: str | None = None
    if payload.website is not None and payload.website.strip():
        website = normalize_website(payload.website)
        if website is None:
            raise ValidationError(
                "Website must be a valid http(s) URL", details={"field": "website"}
            )
        website_domain = extract_domain(website)
        if mark_manual_fields:
            manual_fields.append("website")

    address = clean_text(payload.address, max_length=1000)
    city = clean_text(payload.city, max_length=200) or settings.target_city
    registration_number = normalize_registration_number(payload.registration_number)
    tax_number = normalize_tax_number(payload.tax_number)

    coords = validate_coordinates(payload.latitude, payload.longitude)

    source = _resolve_source_id(session, payload.source_id, default_source_name)
    specs = _build_contact_specs(payload)

    # Duplicate check ------------------------------------------------------
    matches: list[DuplicateMatch] = []
    if coords is None:
        check_lat = check_lon = None
    else:
        check_lat, check_lon = coords
    matches = find_duplicate_matches(
        session,
        name=name,
        website=website,
        registration_number=registration_number,
        address=address,
        city=city,
        latitude=check_lat,
        longitude=check_lon,
        phones=[spec.normalized_value for spec in specs if spec.contact_type == ContactType.PHONE.value],
        emails=[spec.normalized_value for spec in specs if spec.contact_type == ContactType.EMAIL.value],
    )
    auto_matches = [match for match in matches if match.auto_merge]
    if auto_matches and not payload.allow_duplicate:
        raise ConflictError(
            "A likely duplicate company already exists. Review the matches or resubmit with allow_duplicate=true.",
            details={"matches": [duplicate_match_to_dict(match) for match in auto_matches]},
        )
    review_matches = [
        match
        for match in matches
        if match.score >= POSSIBLE_REVIEW_THRESHOLD
        or (payload.allow_duplicate and match.auto_merge)
    ]

    verification_status = str(payload.verification_status)
    discovery_status = (
        str(payload.discovery_status)
        if payload.discovery_status is not None
        else default_discovery_status
    )

    company = Company(
        name=name,
        normalized_name=normalized_name,
        category=category,
        classification_confidence=confidence,
        classification_source=classification_source,
        classification_signals=signals,
        description=description,
        registration_number=registration_number,
        tax_number=tax_number,
        website=website,
        website_domain=website_domain,
        address=address,
        city=city,
        discovery_status=discovery_status,
        verification_status=verification_status,
        manual_fields=manual_fields,
        needs_review=False,
        last_verified_at=utcnow()
        if verification_status in {VerificationStatus.VERIFIED.value, VerificationStatus.INVALID.value}
        else None,
        last_discovered_at=utcnow() if discovery_status != DiscoveryStatus.MANUAL.value else None,
    )
    session.add(company)
    session.flush()

    if coords is not None:
        lat, lon = coords
        accuracy = (
            str(payload.location_accuracy)
            if payload.location_accuracy is not None
            else LocationAccuracy.EXACT.value
        )
        set_company_location(
            company, lat, lon, accuracy=accuracy, source=location_source or "manual"
        )
        if mark_manual_fields:
            manual_fields = list(company.manual_fields or [])
            for field_name in ("location", "location_accuracy", "location_source"):
                if field_name not in manual_fields:
                    manual_fields.append(field_name)
            company.manual_fields = manual_fields

    # Contacts
    for spec in specs:
        contact = Contact(
            company_id=company.id,
            contact_type=spec.contact_type,
            value=spec.value,
            normalized_value=spec.normalized_value,
            is_primary=spec.is_primary,
            verification_status=spec.verification_status,
            source_id=source.id,
            source_url=spec.source_url,
            last_verified_at=utcnow()
            if spec.verification_status
            in {VerificationStatus.VERIFIED.value, VerificationStatus.INVALID.value}
            else None,
        )
        session.add(contact)

    # Source provenance
    session.add(
        CompanySource(
            company_id=company.id,
            source_id=source.id,
            source_record_id=source_record_id,
            source_url=source_url or website,
            raw_data_reference=raw_data,
        )
    )
    session.flush()

    if review_matches:
        company.needs_review = True
        descriptions = ", ".join(
            f"#{match.company.id} {match.company.name} ({match.score:.2f})"
            for match in review_matches[:3]
        )
        company.review_reason = f"Possible duplicate of company {descriptions}"
        for match in review_matches:
            flag_duplicate_candidate(
                session, company.id, match.company.id, match.score, match.reasons
            )

    assign_district_by_coordinates(session, company)
    session.expire(company, ["contacts", "sources"])
    refresh_company_quality(company)

    record_history(
        session,
        company,
        "created",
        None,
        company.name,
        source=source.name,
        verification_status=verification_status,
        note=f"Company created from {source.name}",
    )
    session.commit()
    return get_company_detail(session, company.id)


def _update_manual_field_if_changed(
    session: Session,
    company: Company,
    field_name: str,
    old_value: Any,
    new_value: Any,
    *,
    source: str = "manual",
    note: str | None = None,
) -> bool:
    if old_value == new_value:
        return False
    setattr(company, field_name, new_value)
    mark_manual_field(company, field_name)
    record_history(
        session,
        company,
        field_name,
        old_value,
        new_value,
        source=source,
        verification_status=company.verification_status,
        note=note,
    )
    return True


def update_company(session: Session, company: Company, payload: CompanyUpdate) -> Company:
    if company.merged_into_id is not None:
        raise ConflictError("Cannot edit a company that was merged into another company")
    fields = payload.model_fields_set
    settings = get_settings()
    note = "Manual edit"
    changed = False
    location_changed = False

    if "name" in fields and payload.name is not None:
        new_name = clean_text(payload.name, max_length=500)
        if not new_name:
            raise ValidationError("Company name must not be blank")
        if new_name != company.name:
            old_name = company.name
            company.name = new_name
            company.normalized_name = normalize_company_name(new_name) or fold_text(new_name)
            mark_manual_field(company, "name")
            record_history(
                session, company, "name", old_name, new_name, source="manual", note=note
            )
            changed = True

    if "description" in fields:
        new_description = clean_text(payload.description, max_length=10000, multiline=True)
        changed |= _update_manual_field_if_changed(
            session, company, "description", company.description, new_description, note=note
        )

    if "website" in fields:
        new_website: str | None = None
        new_domain: str | None = None
        if payload.website is not None and payload.website.strip():
            new_website = normalize_website(payload.website)
            if new_website is None:
                raise ValidationError(
                    "Website must be a valid http(s) URL", details={"field": "website"}
                )
            new_domain = extract_domain(new_website)
        old_website, old_domain = company.website, company.website_domain
        if old_website != new_website or old_domain != new_domain:
            company.website = new_website
            company.website_domain = new_domain
            mark_manual_field(company, "website")
            record_history(
                session,
                company,
                "website",
                old_website,
                new_website,
                source="manual",
                note=note,
            )
            changed = True

    if "address" in fields:
        new_address = clean_text(payload.address, max_length=1000)
        address_changed = _update_manual_field_if_changed(
            session, company, "address", company.address, new_address, note=note
        )
        if address_changed:
            changed = True
            company.normalized_address = None
            company.geocoding_provider = None
            company.geocoded_at = None
            location_manual = bool(
                {
                    "location",
                    "latitude",
                    "longitude",
                    "location_accuracy",
                    "location_source",
                }
                & set(company.manual_fields or [])
            ) or company.location_source == "manual"
            if (
                not location_manual
                and (company.location_source or "").startswith("geocoder:")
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
                    source="manual",
                    note="Location cleared after address change; geocode again when ready",
                )
                location_changed = True

    if "city" in fields and payload.city is not None:
        new_city = clean_text(payload.city, max_length=200) or settings.target_city
        changed |= _update_manual_field_if_changed(
            session, company, "city", company.city, new_city, note=note
        )

    if "registration_number" in fields:
        new_reg = normalize_registration_number(payload.registration_number)
        changed |= _update_manual_field_if_changed(
            session, company, "registration_number", company.registration_number, new_reg, note=note
        )

    if "tax_number" in fields:
        new_tax = normalize_tax_number(payload.tax_number)
        changed |= _update_manual_field_if_changed(
            session, company, "tax_number", company.tax_number, new_tax, note=note
        )

    if "category" in fields and payload.category is not None:
        new_category = str(payload.category)
        if new_category != company.category:
            old_category = company.category
            company.category = new_category
            company.classification_confidence = 1.0
            company.classification_source = "manual"
            company.classification_signals = [
                {
                    "kind": "manual",
                    "source": "user",
                    "category": new_category,
                    "value": "category selected manually",
                    "weight": 1.0,
                }
            ]
            mark_manual_field(company, "category")
            record_history(
                session,
                company,
                "category",
                old_category,
                new_category,
                source="manual",
                note="Manual category override",
            )
            changed = True

    lat_in = "latitude" in fields
    lon_in = "longitude" in fields
    accuracy_in = "location_accuracy" in fields
    if lat_in or lon_in:
        new_lat = payload.latitude
        new_lon = payload.longitude
        if new_lat is None and new_lon is None:
            if company.latitude is not None or company.longitude is not None:
                old_location = f"{company.latitude},{company.longitude}"
                clear_company_location(company)
                record_history(
                    session,
                    company,
                    "location",
                    old_location,
                    None,
                    source="manual",
                    note="Location cleared manually",
                )
                location_changed = True
                changed = True
        elif new_lat is None or new_lon is None:
            raise ValidationError("Both latitude and longitude must be provided together")
        else:
            coords = validate_coordinates(new_lat, new_lon)
            assert coords is not None
            old_location = (
                f"{company.latitude},{company.longitude}"
                if company.latitude is not None and company.longitude is not None
                else None
            )
            new_accuracy = (
                str(payload.location_accuracy)
                if accuracy_in and payload.location_accuracy is not None
                else LocationAccuracy.EXACT.value
            )
            set_company_location(
                company, coords[0], coords[1], accuracy=new_accuracy, source="manual"
            )
            for field_name in ("latitude", "longitude", "location", "location_accuracy", "location_source"):
                mark_manual_field(company, field_name)
            record_history(
                session,
                company,
                "location",
                old_location,
                f"{company.latitude},{company.longitude}",
                source="manual",
                note="Location updated manually",
            )
            location_changed = True
            changed = True
    elif accuracy_in:
        if payload.location_accuracy is None:
            raise ValidationError("location_accuracy must be a valid accuracy value")
        if company.latitude is None or company.longitude is None:
            raise ValidationError("Cannot set location_accuracy without coordinates")
        new_accuracy = str(payload.location_accuracy)
        if new_accuracy != company.location_accuracy:
            old_accuracy = company.location_accuracy
            company.location_accuracy = new_accuracy
            company.location_source = "manual"
            mark_manual_field(company, "location_accuracy")
            mark_manual_field(company, "location_source")
            record_history(
                session,
                company,
                "location_accuracy",
                old_accuracy,
                new_accuracy,
                source="manual",
                note="Location accuracy updated manually",
            )
            changed = True

    if "needs_review" in fields and payload.needs_review is not None:
        if payload.needs_review != company.needs_review:
            company.needs_review = payload.needs_review
            changed = True
        if payload.needs_review and "review_reason" in fields and payload.review_reason:
            company.review_reason = clean_text(payload.review_reason, max_length=2000)
            changed = True
        elif not payload.needs_review:
            company.review_reason = None

    if "review_reason" in fields and payload.needs_review is not False:
        new_reason = clean_text(payload.review_reason, max_length=2000)
        if new_reason != company.review_reason:
            company.review_reason = new_reason
            changed = True

    if "city" in fields:
        location_changed = True
    if location_changed:
        old_district_id = company.district_id
        assign_district_by_coordinates(session, company)
        if old_district_id != company.district_id:
            record_history(
                session,
                company,
                "district_id",
                old_district_id,
                company.district_id,
                source="manual",
                note="District reassigned from coordinates",
            )
            changed = True

    if changed:
        refresh_company_quality(company)
    session.commit()
    return get_company_detail(session, company.id)


def verify_company(session: Session, company: Company, payload: VerifyCompanyRequest) -> Company:
    new_status = str(payload.verification_status)
    if new_status not in VERIFICATION_VALUES:
        raise ValidationError(f"Unknown verification status: {new_status}")
    old_status = company.verification_status
    now = utcnow()
    source = clean_text(payload.verification_source, max_length=100) or "manual_review"
    note = clean_text(payload.note, max_length=2000)

    company.verification_status = new_status
    company.last_verified_at = now
    if new_status in {VerificationStatus.VERIFIED.value, VerificationStatus.INVALID.value}:
        company.needs_review = False
        company.review_reason = None
    elif new_status == VerificationStatus.NEEDS_REVIEW.value:
        company.needs_review = True
        company.review_reason = note or "Marked for review"

    record_history(
        session,
        company,
        "verification_status",
        old_status,
        new_status,
        source=source,
        verification_status=new_status,
        note=note,
    )
    refresh_company_quality(company)
    session.commit()
    return get_company_detail(session, company.id)


def delete_company(session: Session, company: Company) -> None:
    merged_children = int(
        session.scalar(
            select(func.count()).select_from(Company).where(Company.merged_into_id == company.id)
        )
        or 0
    )
    if merged_children:
        raise ConflictError(
            "This company is the canonical record for merged duplicates and cannot be deleted"
        )
    session.delete(company)
    session.commit()
