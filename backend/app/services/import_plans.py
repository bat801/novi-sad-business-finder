"""Update planning and persistence helpers for row imports."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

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
from app.services.companies import create_company
from app.services.geo import (
    assign_district_by_coordinates,
    clear_company_location,
    set_company_location,
)
from app.services.import_validation import ImportContact, ValidatedRow
from app.services.normalization import normalize_company_name
from app.services.quality import refresh_company_quality

ACCURACY_RANK: dict[str, int] = {
    LocationAccuracy.UNKNOWN.value: 0,
    LocationAccuracy.APPROXIMATE.value: 1,
    LocationAccuracy.STREET.value: 2,
    LocationAccuracy.BUILDING.value: 3,
    LocationAccuracy.EXACT.value: 3,
}

UNCERTAIN_REVIEW_REASON = "Category classification is uncertain and needs manual review"


@dataclass
class UpdatePlan:
    scalars: dict[str, Any] = field(default_factory=dict)
    normalized_name: str | None = None
    website_domain: str | None = None
    category_update: bool = False
    location: tuple[float, float, str] | None = None
    clear_location: bool = False
    address_changed: bool = False
    clear_geocode_metadata: bool = False
    contacts_to_add: list[ImportContact] = field(default_factory=list)
    changes: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _manual_warning(plan: UpdatePlan, field_name: str) -> None:
    message = f"Manual field '{field_name}' was preserved; imported value was not applied"
    if message not in plan.warnings:
        plan.warnings.append(message)


def build_update_plan(
    company: Company,
    validated: ValidatedRow,
) -> UpdatePlan:
    plan = UpdatePlan()
    manual = set(company.manual_fields or [])

    def scalar_change(field_name: str, old: Any, new: Any) -> bool:
        if old == new:
            return False
        if field_name in manual:
            _manual_warning(plan, field_name)
            return False
        plan.scalars[field_name] = new
        plan.changes.append({"field": field_name, "old": old, "new": new})
        return True

    if validated.name and validated.name != company.name:
        if scalar_change("name", company.name, validated.name):
            plan.normalized_name = normalize_company_name(validated.name) or ""

    if validated.category is not None and validated.category != company.category:
        if scalar_change("category", company.category, validated.category):
            plan.category_update = True

    if "description" in validated.provided and validated.description != company.description:
        scalar_change("description", company.description, validated.description)

    if (
        "website" in validated.provided
        and validated.website
        and validated.website != company.website
    ):
        if scalar_change("website", company.website, validated.website):
            plan.website_domain = validated.website_domain

    address_changed = False
    if "address" in validated.provided and validated.address != company.address:
        if scalar_change("address", company.address, validated.address):
            address_changed = True
            plan.address_changed = True
            plan.clear_geocode_metadata = True

    if "city" in validated.provided and validated.city != company.city:
        scalar_change("city", company.city, validated.city)

    if (
        "registration_number" in validated.provided
        and validated.registration_number != company.registration_number
    ):
        scalar_change(
            "registration_number",
            company.registration_number,
            validated.registration_number,
        )

    if (
        "tax_number" in validated.provided
        and validated.tax_number != company.tax_number
    ):
        scalar_change(
            "tax_number",
            company.tax_number,
            validated.tax_number,
        )

    # Location ------------------------------------------------------------
    location_manual = bool(
        {"location", "latitude", "longitude", "location_accuracy", "location_source"} & manual
    ) or company.location_source == "manual"
    has_coords = company.latitude is not None and company.longitude is not None
    geocoder_derived = (company.location_source or "").startswith("geocoder:")
    stale_geocoder = address_changed and geocoder_derived and not location_manual
    effective_existing_rank = (
        -1
        if stale_geocoder or not has_coords
        else ACCURACY_RANK.get(company.location_accuracy or LocationAccuracy.UNKNOWN.value, 0)
    )

    if validated.latitude is not None and validated.longitude is not None:
        incoming_rank = ACCURACY_RANK.get(validated.location_accuracy, 0)
        coords_changed = (
            not has_coords
            or round(company.latitude or 0.0, 7) != round(validated.latitude, 7)
            or round(company.longitude or 0.0, 7) != round(validated.longitude, 7)
        )
        accuracy_changed = validated.location_accuracy != company.location_accuracy
        if location_manual:
            if coords_changed or accuracy_changed:
                _manual_warning(plan, "location")
        elif not has_coords or incoming_rank >= effective_existing_rank:
            if coords_changed or accuracy_changed:
                old_display = (
                    f"{company.latitude},{company.longitude} ({company.location_accuracy})"
                    if has_coords
                    else None
                )
                new_lat = round(validated.latitude, 7)
                new_lon = round(validated.longitude, 7)
                plan.location = (validated.latitude, validated.longitude, validated.location_accuracy)
                plan.clear_geocode_metadata = True
                plan.changes.append(
                    {
                        "field": "location",
                        "old": old_display,
                        "new": f"{new_lat},{new_lon} ({validated.location_accuracy})",
                    }
                )
        else:
            plan.warnings.append(
                f"Existing location accuracy '{company.location_accuracy}' is stronger than "
                f"imported '{validated.location_accuracy}'; existing location preserved"
            )
    elif stale_geocoder and has_coords:
        plan.clear_location = True
        plan.clear_geocode_metadata = True
        plan.changes.append(
            {
                "field": "location",
                "old": f"{company.latitude},{company.longitude}",
                "new": None,
            }
        )
        plan.warnings.append(
            "Geocoder-derived location cleared because the address changed; geocode again when ready"
        )

    # Contacts ------------------------------------------------------------
    existing_keys = {
        (contact.contact_type, contact.normalized_value)
        for contact in (company.contacts or [])
    }
    added_keys: set[tuple[str, str]] = set()
    for incoming in validated.contacts:
        key = (incoming.contact_type, incoming.normalized_value)
        if key in existing_keys or key in added_keys:
            continue
        added_keys.add(key)
        plan.contacts_to_add.append(incoming)

    return plan


def missing_fields_for_company(
    company: Company,
    plan: UpdatePlan | None = None,
) -> list[str]:
    missing: list[str] = []
    plan = plan or UpdatePlan()
    website = plan.scalars.get("website", company.website)
    address = plan.scalars.get("address", company.address)
    active_existing = [
        contact
        for contact in (company.contacts or [])
        if contact.verification_status != VerificationStatus.INVALID.value
    ]
    email_count = sum(1 for c in active_existing if c.contact_type == ContactType.EMAIL.value)
    phone_count = sum(1 for c in active_existing if c.contact_type == ContactType.PHONE.value)
    email_count += sum(1 for c in plan.contacts_to_add if c.contact_type == ContactType.EMAIL.value)
    phone_count += sum(1 for c in plan.contacts_to_add if c.contact_type == ContactType.PHONE.value)
    if plan.location is not None:
        has_location = True
    elif plan.clear_location:
        has_location = False
    else:
        has_location = company.latitude is not None and company.longitude is not None
    if not website:
        missing.append("website")
    if email_count == 0:
        missing.append("email")
    if phone_count == 0:
        missing.append("phone")
    if not address:
        missing.append("address")
    if not has_location:
        missing.append("coordinates")
    return missing


def touch_source_link(
    session: Session,
    company: Company,
    source: Source,
    validated: ValidatedRow,
    *,
    batch_id: int | None,
    filename: str,
    row_number: int,
) -> CompanySource:
    now = utcnow()
    raw_reference = {
        "import_batch_id": batch_id,
        "filename": filename,
        "row_number": row_number,
    }
    link = session.scalar(
        select(CompanySource).where(
            CompanySource.company_id == company.id,
            CompanySource.source_id == source.id,
            CompanySource.source_record_id == validated.source_record_id,
        )
    )
    if link is None:
        link = CompanySource(
            company_id=company.id,
            source_id=source.id,
            source_record_id=validated.source_record_id,
            source_url=validated.source_url or source.source_url,
            raw_data_reference=raw_reference,
            last_seen_at=now,
        )
        session.add(link)
        if "sources" in company.__dict__:
            company.sources.append(link)
    else:
        link.last_seen_at = now
        link.raw_data_reference = raw_reference
        if validated.source_url:
            link.source_url = validated.source_url
        elif link.source_url is None:
            link.source_url = source.source_url
    return link


def apply_update_plan(
    session: Session,
    source: Source,
    company: Company,
    plan: UpdatePlan,
    validated: ValidatedRow,
    *,
    batch_id: int | None,
    filename: str,
    row_number: int,
) -> int:
    history_source = source.name
    note = f"Updated from import {filename} (row {row_number})"

    for field_name, new_value in plan.scalars.items():
        old_value = getattr(company, field_name)
        setattr(company, field_name, new_value)
        if field_name == "name":
            company.normalized_name = plan.normalized_name or normalize_company_name(new_value) or ""
        elif field_name == "website":
            company.website_domain = plan.website_domain
        elif field_name == "category":
            company.classification_confidence = 1.0
            company.classification_source = "provided"
            company.classification_signals = [
                {
                    "kind": "provided",
                    "source": source.name,
                    "category": new_value,
                    "value": "category provided with the imported record",
                    "weight": 1.0,
                }
            ]
        record_history(
            session,
            company,
            field_name,
            old_value,
            new_value,
            source=history_source,
            verification_status=company.verification_status,
            note=note,
        )

    if plan.clear_geocode_metadata:
        company.normalized_address = None
        company.geocoding_provider = None
        company.geocoded_at = None

    if plan.clear_location:
        old_location = (
            f"{company.latitude},{company.longitude} ({company.location_accuracy})"
            if company.latitude is not None and company.longitude is not None
            else None
        )
        clear_company_location(company)
        record_history(
            session,
            company,
            "location",
            old_location,
            None,
            source=history_source,
            verification_status=company.verification_status,
            note="Geocoder-derived location cleared after address change; geocode again when ready",
        )

    if plan.location is not None:
        lat, lon, accuracy = plan.location
        old_location = (
            f"{company.latitude},{company.longitude} ({company.location_accuracy})"
            if company.latitude is not None and company.longitude is not None
            else None
        )
        set_company_location(company, lat, lon, accuracy=accuracy, source="import")
        record_history(
            session,
            company,
            "location",
            old_location,
            f"{company.latitude},{company.longitude} ({company.location_accuracy})",
            source=history_source,
            verification_status=company.verification_status,
            note=(
                "Location set from import"
                if old_location is None
                else "Location updated from import"
            ),
        )

    primary_types = {
        contact.contact_type
        for contact in (company.contacts or [])
        if contact.is_primary and contact.verification_status != VerificationStatus.INVALID.value
    }
    for incoming in plan.contacts_to_add:
        is_primary = incoming.contact_type not in primary_types
        contact = Contact(
            company_id=company.id,
            contact_type=incoming.contact_type,
            value=incoming.value,
            normalized_value=incoming.normalized_value,
            is_primary=is_primary,
            verification_status=VerificationStatus.DISCOVERED.value,
            source_id=source.id,
            source_url=validated.source_url or source.source_url,
        )
        if "contacts" in company.__dict__:
            company.contacts.append(contact)
        else:
            session.add(contact)
        if is_primary:
            primary_types.add(incoming.contact_type)
        record_history(
            session,
            company,
            f"contact:{incoming.contact_type}",
            None,
            incoming.value,
            source=history_source,
            verification_status=company.verification_status,
            note=note,
        )

    touch_source_link(
        session,
        company,
        source,
        validated,
        batch_id=batch_id,
        filename=filename,
        row_number=row_number,
    )
    company.last_discovered_at = utcnow()

    if plan.location is not None or plan.clear_location or "city" in plan.scalars:
        old_district_id = company.district_id
        assign_district_by_coordinates(session, company)
        if old_district_id != company.district_id:
            record_history(
                session,
                company,
                "district_id",
                old_district_id,
                company.district_id,
                source=history_source,
                verification_status=company.verification_status,
                note="District reassigned from imported coordinates",
            )

    session.flush()
    refresh_company_quality(company)
    session.commit()
    return company.id


def apply_create_row(
    session: Session,
    source: Source,
    validated: ValidatedRow,
    *,
    batch_id: int | None,
    filename: str,
    row_number: int,
) -> int:
    contacts = [
        ContactCreate(
            contact_type=ContactType(item.contact_type),
            value=item.value,
            is_primary=False,
            verification_status=VerificationStatus.DISCOVERED,
            source_url=validated.source_url,
        )
        for item in validated.contacts
    ]
    payload = CompanyCreate(
        name=validated.name or "",
        category=CompanyCategory(validated.category) if validated.category else None,
        description=validated.description,
        website=validated.website,
        address=validated.address,
        city=validated.city,
        registration_number=validated.registration_number,
        tax_number=validated.tax_number,
        latitude=validated.latitude,
        longitude=validated.longitude,
        location_accuracy=(
            LocationAccuracy(validated.location_accuracy)
            if validated.latitude is not None and validated.longitude is not None
            else None
        ),
        verification_status=VerificationStatus.DISCOVERED,
        discovery_status=DiscoveryStatus.DISCOVERED,
        contacts=contacts,
        source_id=source.id,
        allow_duplicate=True,
    )
    company = create_company(
        session,
        payload,
        default_source_name=source.name,
        default_discovery_status=DiscoveryStatus.DISCOVERED.value,
        source_url=validated.source_url,
        source_record_id=validated.source_record_id,
        raw_data={
            "import_batch_id": batch_id,
            "filename": filename,
            "row_number": row_number,
        },
        mark_manual_fields=False,
        location_source="import",
    )
    if validated.category is None and company.category == CompanyCategory.UNCERTAIN.value:
        old_flag = company.needs_review
        if not company.needs_review:
            company.needs_review = True
            company.review_reason = UNCERTAIN_REVIEW_REASON
        elif not company.review_reason or UNCERTAIN_REVIEW_REASON not in company.review_reason:
            company.review_reason = (
                f"{company.review_reason}; {UNCERTAIN_REVIEW_REASON}"
                if company.review_reason
                else UNCERTAIN_REVIEW_REASON
            )
        record_history(
            session,
            company,
            "needs_review",
            "true" if old_flag else "false",
            "true",
            source=source.name,
            note=company.review_reason or UNCERTAIN_REVIEW_REASON,
        )
        refresh_company_quality(company)
        session.commit()
    return company.id
