"""Website enrichment job endpoints (per company)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status as http_status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.enrichment import WebsiteEnrichmentJobRead, WebsiteEnrichmentRequest
from app.services import website_enrichment as service

router = APIRouter(
    prefix="/companies/{company_id}/website-enrichment",
    tags=["website-enrichment"],
)


@router.post(
    "",
    response_model=WebsiteEnrichmentJobRead,
    status_code=http_status.HTTP_202_ACCEPTED,
)
def submit_website_enrichment(
    company_id: int,
    payload: WebsiteEnrichmentRequest | None = None,
    session: Session = Depends(get_db),
) -> WebsiteEnrichmentJobRead:
    """Queue a website crawl and contact extraction job for a company."""
    request = payload or WebsiteEnrichmentRequest()
    return service.submit_enrichment(session, company_id, request)


@router.get("", response_model=list[WebsiteEnrichmentJobRead])
def list_website_enrichment_jobs(
    company_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_db),
) -> list[WebsiteEnrichmentJobRead]:
    """Recent website enrichment jobs for a company, newest first."""
    return service.list_jobs(session, company_id, limit=limit)


@router.get("/{job_id}", response_model=WebsiteEnrichmentJobRead)
def get_website_enrichment_job(
    company_id: int,
    job_id: int,
    session: Session = Depends(get_db),
) -> WebsiteEnrichmentJobRead:
    """Status, warnings and summary of one website enrichment job."""
    return service.get_job(session, company_id, job_id)
