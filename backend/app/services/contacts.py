"""Contact management service (add, edit, verify status, remove, primary flags)."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models import Company, Contact, Source
from app.models.enums import ContactType, VerificationStatus
from app.schemas.company import ContactCreate, ContactUpdate
from app.services.audit import record_history, utcnow
from app.services.normalization import clean_text, normalize_contact
from app.services.quality import refresh_company_quality

VERIFICATION_VALUES = {item.value for item in VerificationStatus}


def _contact_options():
    return (selectinload(Contact.source),)


def get_contact(session: Session, contact_id: int) -> Contact:
    contact = session.scalar(
        select(Contact).where(Contact.id == contact_id).options(*_contact_options())
    )
    if contact is None:
        raise NotFoundError(f"Contact {contact_id} not found")
    return contact


def _manual_source(session: Session) -> Source | None:
    return session.scalar(select(Source).where(Source.name == "Manual entry"))


def _normalize_primary_flags(
    session: Session,
    company: Company,
    contact_type: str,
    *,
    prefer_id: int | None = None,
) -> None:
    records = list(
        session.scalars(
            select(Contact)
            .where(Contact.company_id == company.id, Contact.contact_type == contact_type)
            .order_by(Contact.id.asc())
        ).all()
    )
    if not records:
        session.expire(company, ["contacts"])
        return
    active = [r for r in records if r.verification_status != VerificationStatus.INVALID.value]
    pool = active or records
    chosen: Contact | None = None
    if prefer_id is not None:
        chosen = next((r for r in pool if r.id == prefer_id), None)
    if chosen is None:
        chosen = next((r for r in pool if r.is_primary), pool[0])
    for record in records:
        wanted = record.id == chosen.id
        if record.is_primary != wanted:
            record.is_primary = wanted
    session.flush()
    session.expire(company, ["contacts"])


def _ensure_not_merged(company: Company) -> None:
    if company.merged_into_id is not None:
        raise ConflictError("Cannot modify contacts of a company that was merged")


def add_contact(session: Session, company: Company, payload: ContactCreate) -> Contact:
    _ensure_not_merged(company)
    contact_type = str(payload.contact_type)
    normalized = normalize_contact(contact_type, payload.value)
    if normalized is None:
        raise ValidationError(
            f"Invalid {contact_type} value", details={"field": contact_type, "value": payload.value}
        )
    value, norm_value = normalized

    duplicate = session.scalar(
        select(Contact).where(
            Contact.company_id == company.id,
            Contact.contact_type == contact_type,
            Contact.normalized_value == norm_value,
        )
    )
    if duplicate is not None:
        raise ConflictError(
            "This contact already exists for the company",
            details={"contact_id": duplicate.id},
        )

    source_id = payload.source_id
    if source_id is not None:
        if session.get(Source, source_id) is None:
            raise ValidationError(f"Unknown source_id: {source_id}")
    else:
        manual_source = _manual_source(session)
        source_id = manual_source.id if manual_source is not None else None

    status_value = str(payload.verification_status)
    now = utcnow()
    contact = Contact(
        company_id=company.id,
        contact_type=contact_type,
        value=value,
        normalized_value=norm_value,
        is_primary=bool(payload.is_primary),
        verification_status=status_value,
        source_id=source_id,
        source_url=clean_text(payload.source_url, max_length=1000),
        collected_at=now,
        last_verified_at=now
        if status_value in {VerificationStatus.VERIFIED.value, VerificationStatus.INVALID.value}
        else None,
    )
    session.add(contact)
    session.flush()

    # Determine whether this contact should become primary: requested primary,
    # or no active contact of this type existed before.
    prefer_id: int | None = None
    if contact.is_primary or status_value != VerificationStatus.INVALID.value:
        other_active = session.scalar(
            select(Contact.id).where(
                Contact.company_id == company.id,
                Contact.contact_type == contact_type,
                Contact.id != contact.id,
                Contact.verification_status != VerificationStatus.INVALID.value,
            )
        )
        if contact.is_primary or other_active is None:
            prefer_id = contact.id
    _normalize_primary_flags(session, company, contact_type, prefer_id=prefer_id)

    record_history(
        session,
        company,
        f"contact:{contact_type}",
        None,
        value,
        source="manual",
        verification_status=company.verification_status,
        note=f"Added {contact_type} contact (status: {status_value})",
    )
    refresh_company_quality(company)
    session.commit()
    return get_contact(session, contact.id)


def update_contact(session: Session, contact: Contact, payload: ContactUpdate) -> Contact:
    company = contact.company
    _ensure_not_merged(company)
    fields = payload.model_fields_set
    contact_type = contact.contact_type
    changed = False
    note = "Manual contact update"

    if "value" in fields and payload.value is not None:
        normalized = normalize_contact(contact_type, payload.value)
        if normalized is None:
            raise ValidationError(
                f"Invalid {contact_type} value",
                details={"field": contact_type, "value": payload.value},
            )
        value, norm_value = normalized
        if norm_value != contact.normalized_value:
            collision = session.scalar(
                select(Contact).where(
                    Contact.company_id == company.id,
                    Contact.contact_type == contact_type,
                    Contact.normalized_value == norm_value,
                    Contact.id != contact.id,
                )
            )
            if collision is not None:
                raise ConflictError(
                    "Another contact with the same value already exists for this company",
                    details={"contact_id": collision.id},
                )
            old_value = contact.value
            contact.value = value
            contact.normalized_value = norm_value
            record_history(
                session,
                company,
                f"contact:{contact_type}",
                old_value,
                value,
                source="manual",
                verification_status=company.verification_status,
                note=note,
            )
            changed = True
        elif value != contact.value:
            contact.value = value
            changed = True

    if "verification_status" in fields and payload.verification_status is not None:
        new_status = str(payload.verification_status)
        if new_status not in VERIFICATION_VALUES:
            raise ValidationError(f"Unknown verification status: {new_status}")
        if new_status != contact.verification_status:
            old_status = contact.verification_status
            contact.verification_status = new_status
            if new_status in {
                VerificationStatus.VERIFIED.value,
                VerificationStatus.INVALID.value,
            }:
                contact.last_verified_at = utcnow()
            record_history(
                session,
                company,
                f"contact:{contact_type}:verification_status",
                old_status,
                new_status,
                source="manual",
                verification_status=new_status,
                note=note,
            )
            changed = True

    if "source_url" in fields:
        new_source_url = clean_text(payload.source_url, max_length=1000)
        if new_source_url != contact.source_url:
            contact.source_url = new_source_url
            changed = True

    session.flush()

    prefer_id: int | None = None
    if "is_primary" in fields and payload.is_primary is not None:
        if payload.is_primary:
            prefer_id = contact.id
        else:
            other = session.scalar(
                select(Contact.id)
                .where(
                    Contact.company_id == company.id,
                    Contact.contact_type == contact_type,
                    Contact.id != contact.id,
                    Contact.verification_status != VerificationStatus.INVALID.value,
                )
                .order_by(Contact.id.asc())
                .limit(1)
            )
            prefer_id = other
        changed = True

    if (
        changed
        or "is_primary" in fields
        or "verification_status" in fields
    ):
        _normalize_primary_flags(session, company, contact_type, prefer_id=prefer_id)
        refresh_company_quality(company)

    session.commit()
    return get_contact(session, contact.id)


def delete_contact(session: Session, contact: Contact) -> None:
    company = contact.company
    _ensure_not_merged(company)
    contact_id = contact.id
    contact_type = contact.contact_type
    value = contact.value
    company_id = company.id
    session.delete(contact)
    session.flush()
    session.expire(company, ["contacts"])
    _normalize_primary_flags(session, company, contact_type)
    record_history(
        session,
        company,
        f"contact:{contact_type}",
        value,
        None,
        source="manual",
        verification_status=company.verification_status,
        note=f"Removed {contact_type} contact #{contact_id}",
    )
    refresh_company_quality(company)
    session.commit()
