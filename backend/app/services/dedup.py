"""Duplicate detection, review candidates and safe company merging."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import ConflictError, ValidationError
from app.models import Company, Contact, DuplicateCandidate
from app.models.enums import (
    HUMAN_VERIFICATION_STATUSES,
    VERIFICATION_RANK,
    CompanyCategory,
    DiscoveryStatus,
    DuplicateStatus,
)
from app.services.audit import record_history, utcnow
from app.services.geo import haversine_m, set_company_location
from app.services.normalization import (
    addresses_similar,
    extract_domain,
    is_generic_host,
    normalize_company_name,
    normalize_email,
    normalize_phone,
    normalize_registration_number,
)
from app.services.quality import refresh_company_quality, verification_upgrade_allowed

POSSIBLE_REVIEW_THRESHOLD = 0.45


@dataclass
class DuplicateReason:
    type: str
    weight: float
    detail: str

    def as_dict(self) -> dict:
        return {"type": self.type, "weight": round(self.weight, 3), "detail": self.detail}


@dataclass
class DuplicateMatch:
    company: Company
    score: float
    auto_merge: bool
    match_type: str
    reasons: list[dict] = field(default_factory=list)


def _name_similarity(a: str, b: str) -> tuple[float, bool]:
    if not a or not b:
        return 0.0, False
    if a == b:
        return 1.0, True
    tokens_a = set(a.split())
    tokens_b = set(b.split())
    if len(tokens_a) >= 2 and len(tokens_b) >= 2 and (tokens_a <= tokens_b or tokens_b <= tokens_a):
        return 0.94, False
    return SequenceMatcher(None, a, b).ratio(), False


@dataclass
class DuplicateProbe:
    """In-memory duplicate candidate used for within-file import previews."""

    id: int
    name: str
    normalized_name: str
    website: str | None = None
    website_domain: str | None = None
    category: str | None = None
    registration_number: str | None = None
    address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    phones: tuple[str, ...] = ()
    emails: tuple[str, ...] = ()
    row_number: int | None = None


@dataclass
class _CandidateInput:
    normalized_name: str
    domain: str | None
    registration_number: str | None
    address: str | None
    latitude: float | None
    longitude: float | None
    phones: set[str]
    emails: set[str]


def _score_candidate(
    candidate: _CandidateInput,
    incoming: _CandidateInput,
) -> tuple[float, bool, str, list[dict]] | None:
    reasons: list[DuplicateReason] = []
    score = 0.0
    auto = False
    match_type = ""

    reg_match = bool(
        incoming.registration_number
        and candidate.registration_number
        and candidate.registration_number == incoming.registration_number
    )
    domain_match = bool(
        incoming.domain
        and not is_generic_host(incoming.domain)
        and candidate.domain
        and candidate.domain.lower() == incoming.domain
    )

    shared_phones = incoming.phones & candidate.phones
    shared_emails = incoming.emails & candidate.emails
    support_weight = 0.0

    if reg_match:
        reasons.append(
            DuplicateReason(
                "registration_number",
                1.0,
                f"Same registration number {incoming.registration_number}",
            )
        )
        auto = True
        score = 1.0
        match_type = "registration_number"
    if domain_match:
        reasons.append(DuplicateReason("website_domain", 0.98, f"Same website domain {incoming.domain}"))
        if not auto:
            auto = True
            score = 0.98
            match_type = "website_domain"

    if not (reg_match or domain_match):
        ratio, exact = _name_similarity(incoming.normalized_name, candidate.normalized_name)
        name_label = "exact" if exact else f"{ratio:.2f}"

        if shared_phones:
            weight = 0.35
            support_weight += weight
            reasons.append(DuplicateReason("phone", weight, f"Shared phone {sorted(shared_phones)[0]}"))
        if shared_emails:
            weight = 0.35
            support_weight += weight
            reasons.append(DuplicateReason("email", weight, f"Shared email {sorted(shared_emails)[0]}"))
        if incoming.address and candidate.address and addresses_similar(incoming.address, candidate.address):
            weight = 0.25
            support_weight += weight
            reasons.append(DuplicateReason("address", weight, "Similar address"))
        if (
            incoming.latitude is not None
            and incoming.longitude is not None
            and candidate.latitude is not None
            and candidate.longitude is not None
        ):
            distance = haversine_m(
                incoming.latitude, incoming.longitude, candidate.latitude, candidate.longitude
            )
            if distance <= 60:
                weight = 0.35
            elif distance <= 150:
                weight = 0.25
            elif distance <= 300:
                weight = 0.12
            else:
                weight = 0.0
            if weight:
                support_weight += weight
                reasons.append(DuplicateReason("geo_proximity", weight, f"{distance:.0f} m apart"))

        if exact and incoming.normalized_name:
            reasons.insert(
                0, DuplicateReason("name_exact", 0.5, f"Exact normalized name '{incoming.normalized_name}'")
            )
            if support_weight >= 0.2:
                auto = True
                score = min(0.97, 0.85 + 0.1 * support_weight)
                match_type = "name_and_supporting"
            else:
                score = 0.55
                match_type = "name_exact_only"
        elif incoming.normalized_name and ratio >= 0.92:
            reasons.insert(0, DuplicateReason("name_fuzzy", 0.45, f"Name similarity {name_label}"))
            if support_weight >= 0.45:
                auto = True
                score = min(0.93, 0.82 + 0.1 * support_weight)
                match_type = "fuzzy_name_and_supporting"
            elif support_weight >= 0.2:
                score = 0.68 + 0.1 * support_weight
                match_type = "fuzzy_name_with_support"
            else:
                score = 0.5
                match_type = "fuzzy_name"
        elif incoming.normalized_name and ratio >= 0.82:
            reasons.insert(0, DuplicateReason("name_fuzzy", 0.35, f"Name similarity {name_label}"))
            if support_weight >= 0.2:
                score = 0.45 + 0.3 * support_weight
                match_type = "similar_name_and_support"
            else:
                score = 0.0
        elif support_weight >= 0.35:
            strongest = max(reasons, key=lambda reason: reason.weight) if reasons else None
            score = min(0.8, 0.3 + 0.4 * support_weight)
            match_type = f"{strongest.type}_only" if strongest else "supporting_only"

    if score <= 0:
        return None
    return round(score, 3), auto, match_type, [reason.as_dict() for reason in reasons]


def _incoming_input(
    *,
    name: str,
    website: str | None,
    registration_number: str | None,
    address: str | None,
    latitude: float | None,
    longitude: float | None,
    phones: list[str] | tuple[str, ...],
    emails: list[str] | tuple[str, ...],
) -> _CandidateInput:
    return _CandidateInput(
        normalized_name=normalize_company_name(name),
        domain=extract_domain(website),
        registration_number=normalize_registration_number(registration_number),
        address=address,
        latitude=latitude,
        longitude=longitude,
        phones={p for p in (normalize_phone(value) for value in phones) if p},
        emails={e for e in (normalize_email(value) for value in emails) if e},
    )


def _dedupe_candidates(
    candidate_map: dict[int, Company],
    *,
    normalized_name: str,
    domain: str | None,
    registration_number: str | None,
    address: str | None,
    latitude: float | None,
    longitude: float | None,
    phones: set[str],
    emails: set[str],
) -> list[DuplicateMatch]:
    incoming = _CandidateInput(
        normalized_name=normalized_name,
        domain=domain,
        registration_number=registration_number,
        address=address,
        latitude=latitude,
        longitude=longitude,
        phones=phones,
        emails=emails,
    )
    matches: list[DuplicateMatch] = []
    for company in candidate_map.values():
        candidate = _CandidateInput(
            normalized_name=company.normalized_name or "",
            domain=company.website_domain,
            registration_number=company.registration_number,
            address=company.address,
            latitude=company.latitude,
            longitude=company.longitude,
            phones={
                c.normalized_value
                for c in company.contacts
                if c.contact_type == "phone" and c.verification_status != "invalid"
            },
            emails={
                c.normalized_value
                for c in company.contacts
                if c.contact_type == "email" and c.verification_status != "invalid"
            },
        )
        scored = _score_candidate(candidate, incoming)
        if scored is None:
            continue
        score, auto, match_type, reasons = scored
        matches.append(
            DuplicateMatch(
                company=company,
                score=score,
                auto_merge=auto,
                match_type=match_type,
                reasons=reasons,
            )
        )
    matches.sort(key=lambda match: (not match.auto_merge, -match.score, match.company.id))
    return matches


def find_duplicate_matches_against_probes(
    probes: list[DuplicateProbe],
    *,
    name: str,
    website: str | None = None,
    registration_number: str | None = None,
    address: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    phones: list[str] | tuple[str, ...] = (),
    emails: list[str] | tuple[str, ...] = (),
    limit: int = 5,
) -> list[DuplicateMatch]:
    """In-memory duplicate matching for records not yet committed (import preview)."""
    incoming = _incoming_input(
        name=name,
        website=website,
        registration_number=registration_number,
        address=address,
        latitude=latitude,
        longitude=longitude,
        phones=phones,
        emails=emails,
    )
    matches: list[DuplicateMatch] = []
    for probe in probes:
        candidate = _CandidateInput(
            normalized_name=probe.normalized_name,
            domain=probe.website_domain or extract_domain(probe.website),
            registration_number=probe.registration_number,
            address=probe.address,
            latitude=probe.latitude,
            longitude=probe.longitude,
            phones=set(probe.phones),
            emails=set(probe.emails),
        )
        scored = _score_candidate(candidate, incoming)
        if scored is None:
            continue
        score, auto, match_type, reasons = scored
        matches.append(
            DuplicateMatch(
                company=probe,  # type: ignore[arg-type] - duck-typed candidate
                score=score,
                auto_merge=auto,
                match_type=match_type,
                reasons=reasons,
            )
        )
    matches.sort(key=lambda match: (not match.auto_merge, -match.score, match.company.id))
    return matches[:limit]


def find_duplicate_matches(
    session: Session,
    *,
    name: str,
    website: str | None = None,
    registration_number: str | None = None,
    address: str | None = None,
    city: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    phones: list[str] | tuple[str, ...] = (),
    emails: list[str] | tuple[str, ...] = (),
    exclude_id: int | None = None,
    limit: int = 5,
) -> list[DuplicateMatch]:
    normalized_name = normalize_company_name(name)
    domain = extract_domain(website)
    reg = normalize_registration_number(registration_number)
    norm_phones = {p for p in (normalize_phone(value) for value in phones) if p}
    norm_emails = {e for e in (normalize_email(value) for value in emails) if e}

    base = select(Company).options(selectinload(Company.contacts)).where(Company.merged_into_id.is_(None))
    if exclude_id is not None:
        base = base.where(Company.id != exclude_id)

    candidate_map: dict[int, Company] = {}

    def add_company(company: Company | None) -> None:
        if company is not None and (exclude_id is None or company.id != exclude_id):
            candidate_map.setdefault(company.id, company)

    if reg:
        for company in session.scalars(base.where(Company.registration_number == reg).limit(5)):
            add_company(company)

    if domain and not is_generic_host(domain):
        for company in session.scalars(base.where(Company.website_domain == domain).limit(5)):
            add_company(company)

    if norm_phones or norm_emails:
        values = norm_phones | norm_emails
        contact_company_ids = session.scalars(
            select(Contact.company_id)
            .where(Contact.normalized_value.in_(values), Contact.verification_status != "invalid")
            .limit(200)
        ).all()
        ids = [cid for cid in set(contact_company_ids) if cid != exclude_id]
        if ids:
            for company in session.scalars(base.where(Company.id.in_(ids)).limit(50)):
                add_company(company)

    if normalized_name:
        conds = [Company.normalized_name == normalized_name]
        prefix = normalized_name[:5]
        if len(prefix) >= 3:
            conds.append(Company.normalized_name.like(f"{prefix}%"))
        tokens = [token for token in normalized_name.split() if len(token) >= 4]
        if tokens:
            longest = max(tokens, key=len)
            conds.append(Company.normalized_name.like(f"%{longest}%"))
        for company in session.scalars(base.where(or_(*conds)).limit(80)):
            add_company(company)

    matches = _dedupe_candidates(
        candidate_map,
        normalized_name=normalized_name,
        domain=domain,
        registration_number=reg,
        address=address,
        latitude=latitude,
        longitude=longitude,
        phones=norm_phones,
        emails=norm_emails,
    )
    return matches[:limit]


def flag_duplicate_candidate(
    session: Session,
    company_id: int,
    candidate_company_id: int,
    score: float,
    reasons: list[dict],
) -> DuplicateCandidate | None:
    if company_id == candidate_company_id:
        return None
    low, high = sorted((company_id, candidate_company_id))
    existing = session.scalar(
        select(DuplicateCandidate).where(
            DuplicateCandidate.company_id == low,
            DuplicateCandidate.candidate_company_id == high,
            DuplicateCandidate.status == DuplicateStatus.PENDING.value,
        )
    )
    if existing is not None:
        if score > existing.score:
            existing.score = score
            existing.reasons = reasons
        return existing
    resolved_exists = session.scalar(
        select(DuplicateCandidate).where(
            DuplicateCandidate.company_id == low,
            DuplicateCandidate.candidate_company_id == high,
            DuplicateCandidate.status != DuplicateStatus.PENDING.value,
        )
    )
    if resolved_exists is not None:
        return resolved_exists
    candidate = DuplicateCandidate(
        company_id=low,
        candidate_company_id=high,
        score=round(score, 3),
        reasons=reasons,
        status=DuplicateStatus.PENDING.value,
    )
    session.add(candidate)
    return candidate


def _normalize_primary_contacts(primary: Company) -> None:
    by_type: dict[str, list[Contact]] = {}
    for contact in primary.contacts:
        by_type.setdefault(contact.contact_type, []).append(contact)
    for contacts in by_type.values():
        active = [c for c in contacts if c.verification_status != "invalid"]
        pool = active or contacts
        primary_flags = [c for c in pool if c.is_primary]
        if not primary_flags:
            pool[0].is_primary = True
        else:
            for extra in primary_flags[1:]:
                extra.is_primary = False


def _max_dt(first: datetime | None, second: datetime | None) -> datetime | None:
    if first is None:
        return second
    if second is None:
        return first
    return max(first, second)


def merge_companies(
    session: Session,
    primary: Company,
    duplicate: Company,
    *,
    source: str = "merge",
) -> Company:
    if primary.id == duplicate.id:
        raise ValidationError("A company cannot be merged into itself")
    if primary.merged_into_id is not None:
        raise ConflictError("The target company has already been merged into another company")
    if duplicate.merged_into_id is not None:
        raise ConflictError("The source company has already been merged")
    if duplicate.id < primary.id:
        # Keep the lower id as canonical unless caller explicitly chose otherwise.
        pass

    now = utcnow()
    primary_history_note = f"Merged duplicate company #{duplicate.id} ({duplicate.name})"

    # 1. Contacts -----------------------------------------------------------
    primary_by_key = {(c.contact_type, c.normalized_value): c for c in primary.contacts}
    for contact in list(duplicate.contacts):
        key = (contact.contact_type, contact.normalized_value)
        existing = primary_by_key.get(key)
        if existing is not None:
            if verification_upgrade_allowed(existing.verification_status, contact.verification_status):
                record_history(
                    session,
                    primary,
                    f"contact:{existing.contact_type}:verification_status",
                    existing.verification_status,
                    contact.verification_status,
                    source=source,
                    note=primary_history_note,
                )
                existing.verification_status = contact.verification_status
            if contact.is_primary and not existing.is_primary:
                same_type_primary = any(
                    c.is_primary and c.contact_type == existing.contact_type for c in primary.contacts
                )
                if not same_type_primary:
                    existing.is_primary = True
            if contact.last_verified_at and (
                existing.last_verified_at is None or contact.last_verified_at > existing.last_verified_at
            ):
                existing.last_verified_at = contact.last_verified_at
            if contact.source_url and not existing.source_url:
                existing.source_url = contact.source_url
            duplicate.contacts.remove(contact)
        else:
            contact.company = primary
            primary_by_key[key] = contact
    session.flush()
    _normalize_primary_contacts(primary)

    # 2. Sources ------------------------------------------------------------
    def source_key(link) -> tuple:
        if link.source_record_id:
            return (link.source_id, "record", link.source_record_id)
        if link.source_url:
            return (link.source_id, "url", link.source_url)
        return (link.source_id, "none", None)

    primary_sources = {source_key(link): link for link in primary.sources}
    for link in list(duplicate.sources):
        key = source_key(link)
        existing = primary_sources.get(key)
        if existing is not None:
            existing.last_seen_at = _max_dt(existing.last_seen_at, link.last_seen_at) or now
            if existing.raw_data_reference is None and link.raw_data_reference is not None:
                existing.raw_data_reference = link.raw_data_reference
            if not existing.source_url and link.source_url:
                existing.source_url = link.source_url
            duplicate.sources.remove(link)
        else:
            link.company = primary
            primary_sources[key] = link
    session.flush()

    # 3. Scalar fields (fill only missing/weaker data; never overwrite manual) -
    def copy_field(field_name: str, old_value, new_value) -> None:
        if new_value in (None, "", []):
            return
        if field_name in set(primary.manual_fields or []):
            return
        if old_value not in (None, ""):
            return
        setattr(primary, field_name, new_value)
        record_history(
            session,
            primary,
            field_name,
            old_value,
            new_value,
            source=source,
            note=primary_history_note,
        )

    copy_field("description", primary.description, duplicate.description)
    copy_field("registration_number", primary.registration_number, duplicate.registration_number)
    copy_field("tax_number", primary.tax_number, duplicate.tax_number)
    if not primary.website and duplicate.website and "website" not in set(primary.manual_fields or []):
        copy_field("website", primary.website, duplicate.website)
        if not primary.website_domain:
            primary.website_domain = duplicate.website_domain
    copy_field("address", primary.address, duplicate.address)
    if primary.district_id is None and duplicate.district_id is not None:
        primary.district_id = duplicate.district_id
        record_history(
            session, primary, "district_id", None, duplicate.district_id, source=source, note=primary_history_note
        )

    if primary.latitude is None or primary.longitude is None:
        if duplicate.latitude is not None and duplicate.longitude is not None:
            old_coords = (
                f"{primary.latitude},{primary.longitude}"
                if primary.latitude is not None
                else None
            )
            set_company_location(
                primary,
                duplicate.latitude,
                duplicate.longitude,
                accuracy=duplicate.location_accuracy,
                source=duplicate.location_source or "merge",
            )
            record_history(
                session,
                primary,
                "location",
                old_coords,
                f"{primary.latitude},{primary.longitude}",
                source=source,
                note=primary_history_note,
            )

    if "category" not in set(primary.manual_fields or []):
        primary_is_weak = primary.category in {CompanyCategory.UNCERTAIN.value, CompanyCategory.OTHER.value}
        duplicate_is_target = duplicate.category in {CompanyCategory.IT.value, CompanyCategory.LOGISTICS.value}
        duplicate_better = duplicate_is_target and (
            primary_is_weak or (duplicate.classification_confidence or 0) > (primary.classification_confidence or 0)
        )
        if duplicate_better and primary.category != duplicate.category and duplicate.category in {
            CompanyCategory.IT.value,
            CompanyCategory.LOGISTICS.value,
        }:
            old_category = primary.category
            # Only switch between target categories when the primary had no target category.
            if primary_is_weak:
                primary.category = duplicate.category
                primary.classification_confidence = duplicate.classification_confidence
                primary.classification_source = duplicate.classification_source
                primary.classification_signals = duplicate.classification_signals
                record_history(
                    session,
                    primary,
                    "category",
                    old_category,
                    duplicate.category,
                    source=source,
                    note=primary_history_note,
                )

    if (
        duplicate.verification_status in VERIFICATION_RANK
        and primary.verification_status not in HUMAN_VERIFICATION_STATUSES
        and VERIFICATION_RANK.get(duplicate.verification_status, 0) > VERIFICATION_RANK.get(primary.verification_status, 0)
    ):
        old_status = primary.verification_status
        primary.verification_status = duplicate.verification_status
        primary.last_verified_at = _max_dt(primary.last_verified_at, duplicate.last_verified_at)
        record_history(
            session,
            primary,
            "verification_status",
            old_status,
            duplicate.verification_status,
            source=source,
            note=primary_history_note,
        )

    primary.last_discovered_at = _max_dt(primary.last_discovered_at, duplicate.last_discovered_at)

    # 4. Discovery run links ------------------------------------------------
    from app.models import DiscoveryRunCompany

    for link in list(duplicate.run_links):
        existing_link = session.scalar(
            select(DiscoveryRunCompany).where(
                DiscoveryRunCompany.run_id == link.run_id,
                DiscoveryRunCompany.company_id == primary.id,
            )
        )
        if existing_link is not None:
            existing_link.is_new = existing_link.is_new or link.is_new
            duplicate.run_links.remove(link)
        else:
            link.company = primary
    session.flush()

    # 5. Duplicate candidates ----------------------------------------------
    pending = session.scalars(
        select(DuplicateCandidate).where(
            DuplicateCandidate.status == DuplicateStatus.PENDING.value,
            or_(
                DuplicateCandidate.company_id.in_([primary.id, duplicate.id]),
                DuplicateCandidate.candidate_company_id.in_([primary.id, duplicate.id]),
            ),
        )
    ).all()
    for candidate in pending:
        pair = {candidate.company_id, candidate.candidate_company_id}
        if pair == {primary.id, duplicate.id}:
            candidate.status = DuplicateStatus.MERGED.value
        elif duplicate.id in pair:
            candidate.status = DuplicateStatus.DISMISSED.value
        candidate.resolved_at = now

    # 6. Archive the duplicate ---------------------------------------------
    if primary.needs_review and (primary.review_reason or "").lower().find("duplicate") >= 0:
        primary.needs_review = False
        primary.review_reason = None
    duplicate.merged_into_id = primary.id
    duplicate.discovery_status = DiscoveryStatus.ARCHIVED.value
    duplicate.needs_review = False
    duplicate.review_reason = None
    record_history(
        session,
        duplicate,
        "merged_into_id",
        None,
        primary.id,
        source=source,
        note=f"Merged into company #{primary.id}",
    )

    refresh_company_quality(primary)
    session.flush()
    return primary
