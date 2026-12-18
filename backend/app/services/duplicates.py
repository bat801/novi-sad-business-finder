"""Duplicate candidate review workflow (list, merge, dismiss)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models import Company, DuplicateCandidate
from app.models.enums import DuplicateStatus
from app.schemas.company import DuplicateCandidateRead, DuplicateResolveRequest
from app.services.audit import record_history, utcnow
from app.services.dedup import merge_companies
from app.services.quality import refresh_company_quality

DUPLICATE_STATUS_VALUES = {item.value for item in DuplicateStatus}


def _duplicate_options():
    return (
        selectinload(DuplicateCandidate.company),
        selectinload(DuplicateCandidate.candidate_company),
    )


def list_duplicate_candidates(
    session: Session,
    *,
    status: str = "pending",
    company_id: int | None = None,
) -> list[DuplicateCandidate]:
    if status != "all" and status not in DUPLICATE_STATUS_VALUES:
        raise ValidationError(f"Unknown duplicate status filter: {status}")
    conditions: list[Any] = []
    if status != "all":
        conditions.append(DuplicateCandidate.status == status)
    if company_id is not None:
        conditions.append(
            (DuplicateCandidate.company_id == company_id)
            | (DuplicateCandidate.candidate_company_id == company_id)
        )
    stmt = (
        select(DuplicateCandidate)
        .where(*conditions)
        .options(*_duplicate_options())
        .order_by(DuplicateCandidate.score.desc(), DuplicateCandidate.id.asc())
    )
    return list(session.scalars(stmt).unique().all())


def get_duplicate_candidate(session: Session, candidate_id: int) -> DuplicateCandidate:
    candidate = session.scalar(
        select(DuplicateCandidate)
        .where(DuplicateCandidate.id == candidate_id)
        .options(*_duplicate_options())
    )
    if candidate is None:
        raise NotFoundError(f"Duplicate candidate {candidate_id} not found")
    return candidate


def candidate_to_read(candidate: DuplicateCandidate) -> DuplicateCandidateRead:
    return DuplicateCandidateRead(
        id=candidate.id,
        company_id=candidate.company_id,
        company_name=candidate.company.name if candidate.company is not None else "",
        company_category=candidate.company.category if candidate.company is not None else None,
        candidate_company_id=candidate.candidate_company_id,
        candidate_company_name=(
            candidate.candidate_company.name if candidate.candidate_company is not None else ""
        ),
        candidate_company_category=(
            candidate.candidate_company.category if candidate.candidate_company is not None else None
        ),
        score=candidate.score,
        reasons=list(candidate.reasons or []),
        status=candidate.status,
        created_at=candidate.created_at,
        resolved_at=candidate.resolved_at,
    )


def resolve_duplicate_merge(
    session: Session,
    candidate: DuplicateCandidate,
    payload: DuplicateResolveRequest | None = None,
) -> int:
    if candidate.status != DuplicateStatus.PENDING.value:
        raise ConflictError(
            f"Duplicate candidate is already resolved ({candidate.status})"
        )
    preferred = payload.primary_company_id if payload is not None else None
    pair = {candidate.company_id, candidate.candidate_company_id}
    if preferred is not None and preferred not in pair:
        raise ValidationError("primary_company_id must be one of the two companies in the pair")
    if preferred == candidate.candidate_company_id:
        primary = candidate.candidate_company
        duplicate = candidate.company
    else:
        primary = candidate.company
        duplicate = candidate.candidate_company
    if primary.merged_into_id is not None or duplicate.merged_into_id is not None:
        raise ConflictError("One of the companies has already been merged")
    note = payload.note if payload is not None else None
    merge_companies(
        session,
        primary,
        duplicate,
        source="manual:duplicate_review",
    )
    if note:
        record_history(
            session,
            primary,
            "duplicate_note",
            None,
            note,
            source="manual:duplicate_review",
            note="Accepted duplicate merge",
        )
    session.commit()
    return primary.id


def dismiss_duplicate_candidate(
    session: Session,
    candidate: DuplicateCandidate,
    payload: DuplicateResolveRequest | None = None,
) -> DuplicateCandidate:
    if candidate.status != DuplicateStatus.PENDING.value:
        raise ConflictError(
            f"Duplicate candidate is already resolved ({candidate.status})"
        )
    note = payload.note if payload is not None else None
    candidate.status = DuplicateStatus.DISMISSED.value
    candidate.resolved_at = utcnow()
    for company in (candidate.company, candidate.candidate_company):
        if company is None:
            continue
        record_history(
            session,
            company,
            "duplicate_candidate",
            f"candidate #{candidate.id}",
            "dismissed",
            source="manual:duplicate_review",
            note=note or "Marked as not a duplicate",
        )
        if company.needs_review and (company.review_reason or "").startswith("Possible duplicate"):
            company.needs_review = False
            company.review_reason = None
        refresh_company_quality(company)
    session.commit()
    return get_duplicate_candidate(session, candidate.id)
