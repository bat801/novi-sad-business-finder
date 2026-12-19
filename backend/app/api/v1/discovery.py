"""Discovery catalog and run management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status as http_status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.common import Page
from app.schemas.discovery import (
    AdapterMetadataRead,
    DiscoveryRunCreate,
    DiscoveryRunDetail,
    DiscoveryRunSummary,
)
from app.services import discovery as discovery_service

router = APIRouter(prefix="/discovery", tags=["discovery"])


@router.get("/sources", response_model=list[AdapterMetadataRead])
def list_discovery_sources() -> list[AdapterMetadataRead]:
    """List registered discovery adapters with availability and limitations."""
    return discovery_service.list_source_catalog()


@router.post(
    "/runs",
    response_model=DiscoveryRunDetail,
    status_code=http_status.HTTP_201_CREATED,
)
def create_discovery_run(
    payload: DiscoveryRunCreate,
    session: Session = Depends(get_db),
) -> DiscoveryRunDetail:
    """Validate and queue a discovery run for background execution."""
    return discovery_service.create_run(session, payload)


@router.get("/runs", response_model=Page[DiscoveryRunSummary])
def list_discovery_runs(
    status: str | None = Query(default=None, max_length=32),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    session: Session = Depends(get_db),
) -> Page[DiscoveryRunSummary]:
    """List discovery runs, newest first, optionally filtered by status."""
    return discovery_service.list_runs(
        session, status=status, page=page, page_size=page_size
    )


@router.get("/runs/{run_id}", response_model=DiscoveryRunDetail)
def get_discovery_run(
    run_id: int,
    session: Session = Depends(get_db),
) -> DiscoveryRunDetail:
    """Run progress, per-source steps and touched companies."""
    return discovery_service.get_run_detail(session, run_id)


@router.post(
    "/runs/{run_id}/retry",
    response_model=DiscoveryRunDetail,
    status_code=http_status.HTTP_202_ACCEPTED,
)
def retry_discovery_run(
    run_id: int,
    session: Session = Depends(get_db),
) -> DiscoveryRunDetail:
    """Re-queue failed sources of a finished run; completed sources are kept."""
    return discovery_service.retry_run(session, run_id)


@router.post("/runs/{run_id}/cancel", response_model=DiscoveryRunDetail)
def cancel_discovery_run(
    run_id: int,
    session: Session = Depends(get_db),
) -> DiscoveryRunDetail:
    """Cancel a pending run immediately or request cooperative cancel of a running run."""
    return discovery_service.cancel_run(session, run_id)
