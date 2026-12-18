"""Duplicate candidate review endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.company import (
    CompanyDetail,
    DuplicateCandidateRead,
    DuplicateResolveRequest,
)
from app.services import companies as company_service
from app.services import duplicates as duplicate_service

router = APIRouter(prefix="/duplicates", tags=["duplicates"])


@router.get("", response_model=list[DuplicateCandidateRead])
def list_duplicates(
    status: str = Query(default="pending"),
    company_id: int | None = Query(default=None),
    session: Session = Depends(get_db),
) -> list[DuplicateCandidateRead]:
    candidates = duplicate_service.list_duplicate_candidates(
        session, status=status, company_id=company_id
    )
    return [duplicate_service.candidate_to_read(candidate) for candidate in candidates]


@router.get("/{candidate_id}", response_model=DuplicateCandidateRead)
def get_duplicate(
    candidate_id: int,
    session: Session = Depends(get_db),
) -> DuplicateCandidateRead:
    candidate = duplicate_service.get_duplicate_candidate(session, candidate_id)
    return duplicate_service.candidate_to_read(candidate)


@router.post("/{candidate_id}/merge", response_model=CompanyDetail)
def merge_duplicate(
    candidate_id: int,
    payload: DuplicateResolveRequest | None = None,
    session: Session = Depends(get_db),
) -> CompanyDetail:
    candidate = duplicate_service.get_duplicate_candidate(session, candidate_id)
    primary_id = duplicate_service.resolve_duplicate_merge(session, candidate, payload)
    primary = company_service.get_company_detail(session, primary_id)
    return CompanyDetail.model_validate(primary)


@router.post("/{candidate_id}/dismiss", response_model=DuplicateCandidateRead)
def dismiss_duplicate(
    candidate_id: int,
    payload: DuplicateResolveRequest | None = None,
    session: Session = Depends(get_db),
) -> DuplicateCandidateRead:
    candidate = duplicate_service.get_duplicate_candidate(session, candidate_id)
    updated = duplicate_service.dismiss_duplicate_candidate(session, candidate, payload)
    return duplicate_service.candidate_to_read(updated)
