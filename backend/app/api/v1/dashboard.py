"""Dashboard analytics endpoints backed by live database aggregations."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.dashboard import DashboardSummary, DiscoveryHistory
from app.services import dashboard as dashboard_service

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummary)
def dashboard_summary(session: Session = Depends(get_db)) -> DashboardSummary:
    """Return all dashboard counters and chart breakdowns from actual records."""
    return dashboard_service.get_dashboard_summary(session)


@router.get("/discovery-history", response_model=DiscoveryHistory)
def dashboard_discovery_history(
    days: int = Query(default=30, ge=1, le=365),
    limit: int = Query(default=10, ge=1, le=50),
    session: Session = Depends(get_db),
) -> DiscoveryHistory:
    """Return discovery totals, a UTC daily timeline and recent runs."""
    return dashboard_service.get_discovery_history(session, days=days, limit=limit)
