"""Website enrichment service: job submission, isolated execution and application.

A job resolves the company's official website (stored website, primary website
contact or an explicitly supplied URL), validates that it is a safe public
destination, crawls a small set of relevant pages outside any database
transaction and then applies the extracted contacts/facts in a fresh
transaction. Automated extraction can only upgrade non-human verification
statuses; human ``verified``/``invalid`` decisions are never overwritten.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.core.errors import AppError, ConflictError, NotFoundError, ValidationError
from app.core.security import UnsafeUrlError, validate_public_url
from app.crawler.crawler import CrawlError, CrawlResult, CrawlTarget, WebsiteCrawler
from app.crawler.fetching import MAX_URL_LENGTH
from app.crawler.identity import is_non_crawlable_host, parse_social_url, social_matches_company
from app.db.session import SessionLocal
from app.models import (
    Company,
    CompanySource,
    Contact,
    Source,
    WebsiteEnrichmentJob,
)
from app.models.enums import (
    ACTIVE_ENRICHMENT_STATUSES,
    DiscoveryStatus,
    EnrichmentJobStatus,
    VerificationStatus,
)
from app.schemas.enrichment import WebsiteEnrichmentJobRead, WebsiteEnrichmentRequest
from app.services.audit import record_history, utcnow
from app.services.companies import get_company_entity
from app.services.normalization import (
    clean_text,
    extract_domain,
    normalize_contact,
    normalize_website,
)
from app.services.quality import refresh_company_quality, verification_upgrade_allowed

logger = logging.getLogger("app.services.website_enrichment")

OFFICIAL_WEBSITE_SOURCE_NAME = "Official company website"
MAX_JOB_WARNINGS = 25
MAX_JOB_ERROR_MESSAGE = 2000
MAX_SUMMARY_CONTACTS = 100
SOCIAL_CONTACT_TYPES = {"linkedin", "facebook", "instagram"}


class WebsiteResolutionError(ValidationError):
    """Base error for websites that cannot be crawled."""


class NoWebsiteError(WebsiteResolutionError):
    def __init__(
        self,
        message: str = "Company has no official website to scan. Add a website URL first.",
    ) -> None:
        super().__init__(message, code="no_website")


class InvalidWebsiteError(WebsiteResolutionError):
    """Website URL is malformed, on a non-crawlable host or unsafe to fetch."""


@dataclass(frozen=True)
class WebsiteTarget:
    url: str
    domain: str
    requested_url: str | None = None


@dataclass
class EnrichmentJobOutcome:
    job_id: int
    status: str
    company_id: int | None = None
    website_url: str | None = None
    website_domain: str | None = None
    pages_fetched: int = 0
    identity_matched: bool | None = None
    summary: dict[str, Any] | None = None
    warnings: list[str] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    completed_at: datetime | None = None


@dataclass
class DiscoveryEnrichmentPrep:
    outcome: str  # "ready" | "no_website" | "failed"
    company_id: int
    company_name: str | None = None
    job_id: int | None = None
    website_url: str | None = None
    website_domain: str | None = None
    error_code: str | None = None
    error_message: str | None = None


# --- Website resolution -------------------------------------------------------


def _website_from_contacts(company: Company) -> str | None:
    contacts = [
        contact
        for contact in (company.contacts or [])
        if contact.contact_type == "website"
        and contact.verification_status != VerificationStatus.INVALID.value
    ]
    if not contacts:
        return None
    contacts.sort(key=lambda item: (not item.is_primary, item.id or 0))
    for contact in contacts:
        value = clean_text(contact.value or contact.normalized_value, max_length=1000)
        if value:
            return value
    return None


def resolve_website_target(company: Company, requested_url: str | None = None) -> WebsiteTarget:
    """Pick and validate the crawl target for a company.

    Raises :class:`NoWebsiteError` when no website is available and
    :class:`InvalidWebsiteError` for malformed, non-crawlable or unsafe URLs.
    """
    supplied = clean_text(requested_url, max_length=2000) if requested_url else None
    if requested_url and not supplied:
        raise InvalidWebsiteError(
            "Website URL is invalid.", code="invalid_website_url", details={"field": "website_url"}
        )

    raw_candidate: str | None
    if supplied:
        raw_candidate = supplied
    else:
        stored = clean_text(company.website, max_length=1000)
        raw_candidate = stored or _website_from_contacts(company)

    if not raw_candidate:
        raise NoWebsiteError()

    if len(raw_candidate) > MAX_URL_LENGTH:
        raise InvalidWebsiteError(
            "Website URL is too long.", code="invalid_website_url"
        )
    normalized = normalize_website(raw_candidate)
    if not normalized or len(normalized) > MAX_URL_LENGTH:
        raise InvalidWebsiteError(
            "Website URL is invalid.",
            code="invalid_website_url",
            details={"website_url": raw_candidate[:300]},
        )
    domain = extract_domain(normalized)
    if not domain:
        raise InvalidWebsiteError(
            "Website URL has no valid domain.",
            code="invalid_website_url",
            details={"website_url": normalized[:300]},
        )
    if is_non_crawlable_host(domain):
        raise InvalidWebsiteError(
            "Social media profiles, link hubs and directory listings cannot be crawled "
            "as an official company website.",
            code="website_not_crawlable",
            details={"website_url": normalized},
        )
    try:
        validate_public_url(normalized)
    except UnsafeUrlError as exc:
        raise InvalidWebsiteError(
            f"Website URL is not allowed for crawling: {exc}",
            code="unsafe_website_url",
            details={"website_url": normalized},
        ) from exc
    return WebsiteTarget(url=normalized, domain=domain, requested_url=normalized if supplied else None)


# --- API queries / submission -------------------------------------------------


def _ensure_company_exists(session: Session, company_id: int) -> None:
    exists = session.scalar(select(Company.id).where(Company.id == company_id))
    if exists is None:
        raise NotFoundError(f"Company {company_id} not found")


def _load_job(session: Session, job_id: int, *, populate: bool = True) -> WebsiteEnrichmentJob | None:
    stmt = select(WebsiteEnrichmentJob).where(WebsiteEnrichmentJob.id == job_id)
    if populate:
        stmt = stmt.execution_options(populate_existing=True)
    return session.scalar(stmt)


def get_job(session: Session, company_id: int, job_id: int) -> WebsiteEnrichmentJobRead:
    _ensure_company_exists(session, company_id)
    session.expire_all()
    job = session.scalar(
        select(WebsiteEnrichmentJob)
        .where(
            WebsiteEnrichmentJob.id == job_id,
            WebsiteEnrichmentJob.company_id == company_id,
        )
        .execution_options(populate_existing=True)
    )
    if job is None:
        raise NotFoundError(f"Website enrichment job {job_id} not found")
    return WebsiteEnrichmentJobRead.model_validate(job)


def list_jobs(
    session: Session, company_id: int, *, limit: int = 20
) -> list[WebsiteEnrichmentJobRead]:
    _ensure_company_exists(session, company_id)
    size = max(1, min(int(limit or 20), 100))
    jobs = list(
        session.scalars(
            select(WebsiteEnrichmentJob)
            .where(WebsiteEnrichmentJob.company_id == company_id)
            .order_by(WebsiteEnrichmentJob.id.desc())
            .limit(size)
        ).all()
    )
    return [WebsiteEnrichmentJobRead.model_validate(job) for job in jobs]


def _mark_queue_failed(session: Session, job_id: int) -> None:
    try:
        session.rollback()
        session.expire_all()
        job = _load_job(session, job_id)
        if job is None or job.status not in ACTIVE_ENRICHMENT_STATUSES:
            return
        job.status = EnrichmentJobStatus.FAILED.value
        job.error_code = "queue_unavailable"
        job.error_message = (
            "Website enrichment could not be queued: the background queue is unavailable."
        )
        job.completed_at = utcnow()
        job.celery_task_id = None
        session.commit()
    except Exception:  # noqa: BLE001 - best-effort failure bookkeeping
        session.rollback()
        logger.exception("Could not record queue failure for website enrichment job %s", job_id)


def _queue_job(session: Session, job_id: int) -> None:
    from app.workers.tasks import execute_website_enrichment_job

    try:
        task = execute_website_enrichment_job.delay(job_id)
    except Exception as exc:  # noqa: BLE001 - broker or dispatch failure
        logger.warning(
            "Could not queue website enrichment job %s (%s)",
            job_id,
            type(exc).__name__,
            extra={"event": "website_enrichment_queue_failed", "job_id": job_id},
        )
        _mark_queue_failed(session, job_id)
        raise AppError(
            "The website enrichment job could not be queued for background execution. "
            "The background queue may be unavailable.",
            status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE,
            code="queue_unavailable",
            details={"job_id": job_id},
        ) from exc

    task_id = getattr(task, "id", None)
    if task_id:
        try:
            session.expire_all()
            job = session.get(WebsiteEnrichmentJob, job_id)
            if job is not None:
                job.celery_task_id = str(task_id)[:100]
                session.commit()
        except Exception:  # noqa: BLE001 - task id persistence is non-critical
            session.rollback()
            logger.warning(
                "Could not persist Celery task id for website enrichment job %s", job_id
            )
    session.expire_all()


def submit_enrichment(
    session: Session, company_id: int, payload: WebsiteEnrichmentRequest
) -> WebsiteEnrichmentJobRead:
    company = get_company_entity(session, company_id)
    if company.merged_into_id is not None:
        raise ConflictError(
            "Company was merged into another record; enrich the canonical company instead."
        )
    target = resolve_website_target(company, payload.website_url)

    active_id = session.scalar(
        select(WebsiteEnrichmentJob.id)
        .where(
            WebsiteEnrichmentJob.company_id == company_id,
            WebsiteEnrichmentJob.status.in_(ACTIVE_ENRICHMENT_STATUSES),
        )
        .order_by(WebsiteEnrichmentJob.id.desc())
        .limit(1)
    )
    if active_id is not None:
        raise ConflictError(
            "A website enrichment job is already queued or running for this company.",
            details={"job_id": active_id},
        )

    job = WebsiteEnrichmentJob(
        company_id=company_id,
        requested_url=target.requested_url,
        website_url=target.url,
        website_domain=target.domain,
        status=EnrichmentJobStatus.PENDING.value,
        pages_fetched=0,
        origin="company_detail",
    )
    session.add(job)
    session.commit()
    job_id = job.id
    _queue_job(session, job_id)
    return get_job(session, company_id, job_id)


def inspect_discovery_enrichment(company_id: int) -> DiscoveryEnrichmentPrep:
    """Resolve a discovery company's website without creating a job yet."""
    session = SessionLocal()
    try:
        company = session.scalar(
            select(Company)
            .where(Company.id == company_id)
            .options(selectinload(Company.contacts))
            .execution_options(populate_existing=True)
        )
        if company is None:
            return DiscoveryEnrichmentPrep(
                outcome="failed",
                company_id=company_id,
                error_code="company_not_found",
                error_message="The company no longer exists.",
            )
        company_name = company.name
        if company.merged_into_id is not None:
            return DiscoveryEnrichmentPrep(
                outcome="failed",
                company_id=company_id,
                company_name=company_name,
                error_code="company_merged",
                error_message="The company was merged into another record.",
            )
        try:
            target = resolve_website_target(company, None)
        except NoWebsiteError as exc:
            return DiscoveryEnrichmentPrep(
                outcome="no_website",
                company_id=company_id,
                company_name=company_name,
                error_code=exc.code,
                error_message=exc.message,
            )
        except InvalidWebsiteError as exc:
            return DiscoveryEnrichmentPrep(
                outcome="failed",
                company_id=company_id,
                company_name=company_name,
                error_code=exc.code,
                error_message=exc.message,
            )
        return DiscoveryEnrichmentPrep(
            outcome="ready",
            company_id=company_id,
            company_name=company_name,
            website_url=target.url,
            website_domain=target.domain,
        )
    except Exception as exc:  # noqa: BLE001 - discovery isolates per-company failures
        logger.exception("Could not inspect website for company %s", company_id)
        return DiscoveryEnrichmentPrep(
            outcome="failed",
            company_id=company_id,
            error_code="internal_error",
            error_message=f"Could not inspect the company's website ({type(exc).__name__}).",
        )
    finally:
        session.close()


def create_discovery_enrichment_job(
    company_id: int,
    *,
    discovery_run_id: int,
    website_url: str,
    website_domain: str,
) -> DiscoveryEnrichmentPrep:
    """Persist a pending enrichment job for a validated discovery website."""
    session = SessionLocal()
    try:
        active_id = session.scalar(
            select(WebsiteEnrichmentJob.id)
            .where(
                WebsiteEnrichmentJob.company_id == company_id,
                WebsiteEnrichmentJob.status.in_(ACTIVE_ENRICHMENT_STATUSES),
            )
            .limit(1)
        )
        if active_id is not None:
            return DiscoveryEnrichmentPrep(
                outcome="failed",
                company_id=company_id,
                error_code="enrichment_conflict",
                error_message=(
                    "Another website enrichment job is already queued or running for this company."
                ),
            )
        job = WebsiteEnrichmentJob(
            company_id=company_id,
            requested_url=None,
            website_url=website_url,
            website_domain=website_domain,
            status=EnrichmentJobStatus.PENDING.value,
            pages_fetched=0,
            origin="discovery",
            discovery_run_id=discovery_run_id,
        )
        session.add(job)
        session.commit()
        return DiscoveryEnrichmentPrep(
            outcome="ready",
            company_id=company_id,
            job_id=job.id,
            website_url=website_url,
            website_domain=website_domain,
        )
    except Exception as exc:  # noqa: BLE001 - discovery isolates per-company failures
        session.rollback()
        logger.exception(
            "Could not create discovery enrichment job for company %s", company_id
        )
        return DiscoveryEnrichmentPrep(
            outcome="failed",
            company_id=company_id,
            error_code="internal_error",
            error_message=f"Could not queue website enrichment ({type(exc).__name__}).",
        )
    finally:
        session.close()


# --- Isolated job execution ---------------------------------------------------


def _outcome_from_job(job: WebsiteEnrichmentJob) -> EnrichmentJobOutcome:
    return EnrichmentJobOutcome(
        job_id=job.id,
        status=job.status,
        company_id=job.company_id,
        website_url=job.website_url,
        website_domain=job.website_domain,
        pages_fetched=int(job.pages_fetched or 0),
        identity_matched=job.identity_matched,
        summary=job.summary,
        warnings=list(job.warnings or []),
        error_code=job.error_code,
        error_message=job.error_message,
        completed_at=job.completed_at,
    )


def _fail_job_in_session(
    session: Session, job: WebsiteEnrichmentJob, error_code: str, error_message: str
) -> None:
    job.status = EnrichmentJobStatus.FAILED.value
    job.error_code = (clean_text(error_code, max_length=64) or "error")[:64]
    job.error_message = (
        clean_text(error_message, max_length=MAX_JOB_ERROR_MESSAGE) or "Website enrichment failed."
    )
    job.completed_at = utcnow()
    job.pages_fetched = 0
    job.identity_matched = None
    job.identity_evidence = None
    job.summary = None
    session.commit()


def _mark_job_failed(job_id: int, error_code: str, error_message: str) -> EnrichmentJobOutcome:
    session = SessionLocal()
    try:
        job = _load_job(session, job_id)
        if job is None:
            return EnrichmentJobOutcome(
                job_id=job_id, status="missing", error_code=error_code, error_message=error_message
            )
        if job.status not in ACTIVE_ENRICHMENT_STATUSES:
            return _outcome_from_job(job)
        _fail_job_in_session(session, job, error_code, error_message)
        return _outcome_from_job(job)
    except Exception:  # noqa: BLE001 - failure bookkeeping must never raise
        session.rollback()
        logger.exception("Could not mark website enrichment job %s as failed", job_id)
        return EnrichmentJobOutcome(
            job_id=job_id, status="failed", error_code=error_code, error_message=error_message
        )
    finally:
        session.close()


def _mark_job_cancelled(job_id: int, message: str) -> EnrichmentJobOutcome:
    session = SessionLocal()
    try:
        job = _load_job(session, job_id)
        if job is None:
            return EnrichmentJobOutcome(job_id=job_id, status="missing")
        if job.status not in ACTIVE_ENRICHMENT_STATUSES:
            return _outcome_from_job(job)
        job.status = EnrichmentJobStatus.CANCELLED.value
        job.completed_at = utcnow()
        job.error_code = None
        job.error_message = clean_text(message, max_length=MAX_JOB_ERROR_MESSAGE)
        # Cancelled crawls discard all partial extraction results.
        job.pages_fetched = 0
        job.identity_matched = None
        job.identity_evidence = None
        job.summary = None
        job.warnings = []
        session.commit()
        return _outcome_from_job(job)
    except Exception:  # noqa: BLE001 - cancellation bookkeeping must never raise
        session.rollback()
        logger.exception("Could not mark website enrichment job %s as cancelled", job_id)
        return EnrichmentJobOutcome(job_id=job_id, status="cancelled", error_message=message)
    finally:
        session.close()


def mark_enrichment_job_crashed(job_id: int, error_type: str) -> None:
    """Best-effort failure bookkeeping when job execution itself crashes."""
    _mark_job_failed(
        job_id,
        "internal_error",
        f"Website enrichment failed unexpectedly ({error_type}). Check worker logs for details.",
    )


def _safe_cancel_check(cancel_check: Callable[[], bool] | None) -> bool:
    if cancel_check is None:
        return False
    try:
        return bool(cancel_check())
    except Exception:  # noqa: BLE001 - treat a broken check as not cancelled
        logger.exception("Website enrichment cancellation check failed")
        return False


def _ensure_official_website_source(session: Session) -> Source:
    source = session.scalar(select(Source).where(Source.name == OFFICIAL_WEBSITE_SOURCE_NAME))
    if source is None:
        source = Source(
            name=OFFICIAL_WEBSITE_SOURCE_NAME,
            source_type="website",
            reliability_level="high",
            description=(
                "Publicly accessible pages of a company's own website (home, contact, about, "
                "imprint pages). Contact details found here are source-confirmed, not verified."
            ),
        )
        session.add(source)
        session.flush()
    return source


def _apply_crawl_result(
    session: Session,
    company: Company,
    job: WebsiteEnrichmentJob,
    result: CrawlResult,
    source: Source,
) -> tuple[dict[str, Any], dict[str, Any] | None, bool, list[str]]:
    now = utcnow()
    domain = (
        result.website_domain
        or job.website_domain
        or extract_domain(result.final_url or result.start_url or "")
        or "unknown"
    )
    history_source = f"website:{domain}"[:100]
    site_url = (
        normalize_website(result.final_url or result.start_url or "")
        or job.website_url
        or result.start_url
        or ""
    )
    identity = result.identity
    identity_matched = bool(identity.matched) if identity is not None else False
    identity_dict = identity.to_dict() if identity is not None else None
    manual = set(company.manual_fields or [])

    warnings: list[str] = []

    def add_warning(message: str) -> None:
        text = clean_text(message, max_length=300)
        if text and text not in warnings and len(warnings) < MAX_JOB_WARNINGS:
            warnings.append(text)

    for warning in result.warnings or []:
        add_warning(warning)

    fields_updated: list[str] = []

    def fill_company_field(
        field_name: str, incoming: str | None, *, max_length: int, multiline: bool = False
    ) -> None:
        if not incoming:
            return
        current = getattr(company, field_name)
        if current is not None and str(current).strip():
            return
        if field_name in manual:
            return
        value = clean_text(incoming, max_length=max_length, multiline=multiline)
        if not value:
            return
        setattr(company, field_name, value)
        record_history(
            session,
            company,
            field_name,
            current,
            value,
            source=history_source,
            note=f"Filled from {source.name}",
        )
        fields_updated.append(field_name)

    if identity_matched:
        fill_company_field("description", result.description, max_length=2000, multiline=True)
        fill_company_field("address", result.address, max_length=1000)

        if not company.website and "website" not in manual and site_url:
            old_website = company.website
            company.website = site_url
            company.website_domain = extract_domain(site_url) or domain
            record_history(
                session,
                company,
                "website",
                old_website,
                site_url,
                source=history_source,
                note=f"Filled from {source.name}",
            )
            fields_updated.append("website")
        elif (
            company.website
            and not company.website_domain
            and "website" not in manual
        ):
            website_domain = extract_domain(company.website)
            if website_domain:
                company.website_domain = website_domain
                record_history(
                    session,
                    company,
                    "website_domain",
                    None,
                    website_domain,
                    source=history_source,
                    note=f"Derived from {source.name} website",
                )
                fields_updated.append("website_domain")

        raw_reference = {
            "website_domain": domain,
            "website_url": site_url,
            "pages_fetched": int(result.pages_fetched or 0),
            "identity_matched": identity_matched,
            "identity_score": float(identity.score) if identity is not None else 0.0,
            "job_id": job.id,
        }
        link = next(
            (
                item
                for item in (company.sources or [])
                if item.source_id == source.id and item.source_record_id == domain
            ),
            None,
        )
        if link is None:
            link = CompanySource(
                source_id=source.id,
                source_record_id=domain,
                source_url=site_url or None,
                raw_data_reference=raw_reference,
                last_seen_at=now,
            )
            company.sources.append(link)
            session.add(link)
        else:
            link.last_seen_at = now
            if site_url:
                link.source_url = site_url
            link.raw_data_reference = raw_reference

        if (
            "verification_status" not in manual
            and verification_upgrade_allowed(
                company.verification_status, VerificationStatus.SOURCE_CONFIRMED.value
            )
        ):
            old_status = company.verification_status
            company.verification_status = VerificationStatus.SOURCE_CONFIRMED.value
            record_history(
                session,
                company,
                "verification_status",
                old_status,
                company.verification_status,
                source=history_source,
                verification_status=company.verification_status,
                note=f"Upgraded after identity match with {source.name}",
            )
            fields_updated.append("verification_status")

        if (
            "discovery_status" not in manual
            and company.discovery_status
            in {DiscoveryStatus.DISCOVERED.value, DiscoveryStatus.NEEDS_ENRICHMENT.value}
        ):
            old_discovery_status = company.discovery_status
            company.discovery_status = DiscoveryStatus.ENRICHED.value
            record_history(
                session,
                company,
                "discovery_status",
                old_discovery_status,
                company.discovery_status,
                source=history_source,
                verification_status=company.verification_status,
                note="Marked enriched after official website crawl",
            )
            fields_updated.append("discovery_status")

    existing_by_key: dict[tuple[str, str], Contact] = {}
    social_index: dict[tuple[str, str], Contact] = {}
    for existing in company.contacts or []:
        existing_by_key[(existing.contact_type, existing.normalized_value)] = existing
        if existing.contact_type in SOCIAL_CONTACT_TYPES:
            parsed = parse_social_url(existing.value) or parse_social_url(existing.normalized_value)
            if parsed is not None and parsed.contact_type == existing.contact_type:
                social_index.setdefault((existing.contact_type, parsed.slug.lower()), existing)

    primary_types = {
        contact.contact_type
        for contact in (company.contacts or [])
        if contact.is_primary
        and contact.verification_status != VerificationStatus.INVALID.value
    }
    contacts_added_by_type: dict[str, int] = {}
    contacts_upgraded = 0
    contacts_unchanged = 0
    processed_items: list[dict[str, Any]] = []
    source_confirmed_status = VerificationStatus.SOURCE_CONFIRMED.value
    needs_review_status = VerificationStatus.NEEDS_REVIEW.value

    def process_contact(
        contact_type: str,
        display_value: str,
        normalized_value: str,
        contact_source_url: str | None,
        incoming_status: str,
        *,
        existing: Contact | None,
        social_slug: str | None = None,
    ) -> None:
        nonlocal contacts_upgraded, contacts_unchanged
        if existing is not None:
            if verification_upgrade_allowed(existing.verification_status, incoming_status):
                old_status = existing.verification_status
                existing.verification_status = incoming_status
                record_history(
                    session,
                    company,
                    f"contact:{contact_type}:verification_status",
                    old_status,
                    incoming_status,
                    source=history_source,
                    verification_status=incoming_status,
                    note=f"Upgraded {contact_type} contact after official website crawl",
                )
                contacts_upgraded += 1
                outcome = "upgraded"
            else:
                contacts_unchanged += 1
                outcome = "existing"
            processed_items.append(
                {
                    "contact_type": contact_type,
                    "value": existing.value,
                    "normalized_value": existing.normalized_value,
                    "verification_status": existing.verification_status,
                    "source_url": existing.source_url or contact_source_url,
                    "outcome": outcome,
                }
            )
            return

        is_primary = contact_type not in primary_types
        contact = Contact(
            company_id=company.id,
            contact_type=contact_type,
            value=display_value,
            normalized_value=normalized_value,
            is_primary=is_primary,
            verification_status=incoming_status,
            source_id=source.id,
            source_url=contact_source_url or site_url or None,
            collected_at=now,
            last_verified_at=None,
        )
        company.contacts.append(contact)
        session.add(contact)
        existing_by_key[(contact_type, normalized_value)] = contact
        if social_slug:
            social_index[(contact_type, social_slug.lower())] = contact
        if is_primary:
            primary_types.add(contact_type)
        contacts_added_by_type[contact_type] = contacts_added_by_type.get(contact_type, 0) + 1
        record_history(
            session,
            company,
            f"contact:{contact_type}",
            None,
            display_value,
            source=history_source,
            verification_status=incoming_status,
            note=f"Added {contact_type} contact from {source.name}",
        )
        processed_items.append(
            {
                "contact_type": contact_type,
                "value": display_value,
                "normalized_value": normalized_value,
                "verification_status": incoming_status,
                "source_url": contact_source_url or site_url or None,
                "outcome": "added",
            }
        )

    email_status = source_confirmed_status if identity_matched else needs_review_status
    for item in result.emails or []:
        normalized = item.normalized_value or item.value
        normalized_pair = normalize_contact("email", normalized)
        if normalized_pair is None:
            add_warning("Skipped an invalid email address found on the website.")
            continue
        display_value, normalized_value = normalized_pair
        process_contact(
            "email",
            display_value,
            normalized_value,
            item.source_url,
            email_status,
            existing=existing_by_key.get(("email", normalized_value)),
        )

    for item in result.phones or []:
        normalized = item.normalized_value
        if not normalized:
            continue
        display_value = clean_text(item.value, max_length=64) or normalized
        process_contact(
            "phone",
            display_value,
            normalized,
            item.source_url,
            email_status,
            existing=existing_by_key.get(("phone", normalized)),
        )

    social_domain = company.website_domain or domain
    for social in result.socials or []:
        parsed = parse_social_url(social.url)
        if parsed is None:
            continue
        contact_type = parsed.contact_type
        slug_matches = social_matches_company(
            contact_type,
            parsed.url,
            social.anchor_text,
            company.name,
            social_domain,
        )
        if identity_matched and not slug_matches:
            add_warning(
                f"Social profile {parsed.url} does not clearly reference the company and was marked for review."
            )
        incoming_status = (
            source_confirmed_status
            if identity_matched and slug_matches
            else needs_review_status
        )
        normalized_pair = normalize_contact(contact_type, parsed.url)
        if normalized_pair is None:
            continue
        display_value, normalized_value = normalized_pair
        existing = social_index.get((contact_type, parsed.slug.lower())) or existing_by_key.get(
            (contact_type, normalized_value)
        )
        process_contact(
            contact_type,
            display_value,
            normalized_value,
            social.source_url,
            incoming_status,
            existing=existing,
            social_slug=parsed.slug,
        )

    contacts_added = sum(contacts_added_by_type.values())
    summary: dict[str, Any] = {
        "website_url": site_url,
        "website_domain": domain,
        "pages_fetched": int(result.pages_fetched or 0),
        "pages": [page.to_dict() for page in (result.pages or [])],
        "identity_matched": identity_matched,
        "identity_score": float(identity.score) if identity is not None else 0.0,
        "source_linked": bool(identity_matched),
        "company_fields_updated": fields_updated,
        "contacts_added": contacts_added,
        "contacts_added_by_type": contacts_added_by_type,
        "contacts_upgraded": contacts_upgraded,
        "contacts_unchanged": contacts_unchanged,
        "contacts_processed": len(processed_items),
        "contacts": processed_items[:MAX_SUMMARY_CONTACTS],
    }
    refresh_company_quality(company)
    return summary, identity_dict, identity_matched, warnings


def _apply_result_and_complete(job_id: int, result: CrawlResult) -> EnrichmentJobOutcome:
    session = SessionLocal()
    try:
        job = _load_job(session, job_id)
        if job is None:
            return EnrichmentJobOutcome(job_id=job_id, status="missing")
        if job.status not in ACTIVE_ENRICHMENT_STATUSES:
            return _outcome_from_job(job)
        company = session.scalar(
            select(Company)
            .where(Company.id == job.company_id)
            .options(selectinload(Company.contacts), selectinload(Company.sources))
            .execution_options(populate_existing=True)
        )
        if company is None:
            _fail_job_in_session(
                session, job, "company_not_found", "The company no longer exists."
            )
            return _outcome_from_job(job)
        if company.merged_into_id is not None:
            _fail_job_in_session(
                session,
                job,
                "company_merged",
                "The company was merged into another record.",
            )
            return _outcome_from_job(job)

        source = _ensure_official_website_source(session)
        summary, identity_dict, identity_matched, warnings = _apply_crawl_result(
            session, company, job, result, source
        )
        job.status = EnrichmentJobStatus.COMPLETED.value
        job.completed_at = utcnow()
        job.pages_fetched = int(result.pages_fetched or 0)
        job.identity_matched = identity_matched
        job.identity_evidence = identity_dict
        job.summary = summary
        job.warnings = warnings
        job.error_code = None
        job.error_message = None
        session.commit()
        return EnrichmentJobOutcome(
            job_id=job_id,
            status=job.status,
            company_id=company.id,
            website_url=summary.get("website_url"),
            website_domain=summary.get("website_domain"),
            pages_fetched=int(result.pages_fetched or 0),
            identity_matched=identity_matched,
            summary=summary,
            warnings=warnings,
            completed_at=job.completed_at,
        )
    except Exception as exc:  # noqa: BLE001 - job failures are persisted, not raised
        session.rollback()
        logger.exception("Website enrichment job %s failed while applying results", job_id)
        return _mark_job_failed(
            job_id,
            "internal_error",
            f"Website enrichment failed unexpectedly ({type(exc).__name__}).",
        )
    finally:
        session.close()


def execute_enrichment_job(
    job_id: int, *, cancel_check: Callable[[], bool] | None = None
) -> EnrichmentJobOutcome:
    """Run one enrichment job: crawl outside a transaction, then apply atomically."""
    settings = get_settings()
    session = SessionLocal()
    try:
        job = _load_job(session, job_id)
        if job is None:
            return EnrichmentJobOutcome(job_id=job_id, status="missing")
        if job.status not in ACTIVE_ENRICHMENT_STATUSES:
            return _outcome_from_job(job)
        company = session.get(Company, job.company_id)
        if company is None:
            _fail_job_in_session(
                session, job, "company_not_found", "The company no longer exists."
            )
            return _outcome_from_job(job)
        if company.merged_into_id is not None:
            _fail_job_in_session(
                session,
                job,
                "company_merged",
                "The company was merged into another record.",
            )
            return _outcome_from_job(job)
        start_url = job.website_url or job.requested_url
        if not start_url:
            _fail_job_in_session(
                session, job, "invalid_url", "No website URL is available for this job."
            )
            return _outcome_from_job(job)
        crawl_target = CrawlTarget(
            company_name=company.name,
            company_domain=job.website_domain or extract_domain(start_url),
            registration_number=company.registration_number,
            tax_number=company.tax_number,
        )
        domain_hint = job.website_domain
        job.status = EnrichmentJobStatus.RUNNING.value
        job.started_at = job.started_at or utcnow()
        job.completed_at = None
        job.error_code = None
        job.error_message = None
        session.commit()
    except Exception as exc:  # noqa: BLE001 - job failures are persisted, not raised
        session.rollback()
        logger.exception("Could not start website enrichment job %s", job_id)
        return _mark_job_failed(
            job_id,
            "internal_error",
            f"Website enrichment failed unexpectedly ({type(exc).__name__}).",
        )
    finally:
        session.close()

    crawler = WebsiteCrawler(settings)
    try:
        result = crawler.crawl(
            start_url,
            target=crawl_target,
            cancel_check=cancel_check,
            website_domain=domain_hint,
        )
    except CrawlError as exc:
        return _mark_job_failed(job_id, exc.code, exc.message)
    except Exception as exc:  # noqa: BLE001 - isolate unexpected crawler failures
        logger.exception("Website crawl for enrichment job %s crashed", job_id)
        return _mark_job_failed(
            job_id,
            "internal_error",
            f"Website crawl failed unexpectedly ({type(exc).__name__}).",
        )

    cancelled = bool(result.cancelled) or _safe_cancel_check(cancel_check)
    if cancelled:
        return _mark_job_cancelled(job_id, "Website enrichment was cancelled during the crawl.")

    return _apply_result_and_complete(job_id, result)
