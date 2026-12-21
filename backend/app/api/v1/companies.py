"""Company CRUD, directory listing, map points and verification endpoints."""

from __future__ import annotations

import math
from typing import Any

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_company_filters
from app.core.errors import ValidationError
from app.db.session import get_db
from app.models import Company
from app.schemas.common import Page
from app.schemas.company import (
    CompanyCreate,
    CompanyDetail,
    CompanyMapPoint,
    CompanySummary,
    CompanyUpdate,
    GeocodeCompanyRequest,
    MapResponse,
    MergeCompanyRequest,
    VerifyCompanyRequest,
)
from app.services import companies as service
from app.services import geocoding as geocoding_service
from app.services.dedup import merge_companies

router = APIRouter(prefix="/companies", tags=["companies"])


@router.get("", response_model=Page[CompanySummary])
def list_companies_endpoint(
    filters: service.CompanyFilters = Depends(get_company_filters),
    session: Session = Depends(get_db),
) -> Page[CompanySummary]:
    items, total, page_size = service.list_companies(session, filters)
    pages = math.ceil(total / page_size) if total else 0
    return Page[CompanySummary](
        items=[CompanySummary.model_validate(item) for item in items],
        total=total,
        page=max(1, filters.page),
        page_size=page_size,
        pages=pages,
    )


@router.get("/map", response_model=MapResponse)
def companies_map_endpoint(
    filters: service.CompanyFilters = Depends(get_company_filters),
    min_lat: float | None = Query(default=None, ge=-90, le=90),
    min_lon: float | None = Query(default=None, ge=-180, le=180),
    max_lat: float | None = Query(default=None, ge=-90, le=90),
    max_lon: float | None = Query(default=None, ge=-180, le=180),
    session: Session = Depends(get_db),
) -> MapResponse:
    bbox_values = [min_lat, min_lon, max_lat, max_lon]
    bbox: tuple[float, float, float, float] | None = None
    if any(value is not None for value in bbox_values):
        if any(value is None for value in bbox_values):
            raise ValidationError(
                "Provide all four bounding box parameters (min_lat, min_lon, max_lat, max_lon) or none"
            )
        assert min_lat is not None and min_lon is not None and max_lat is not None and max_lon is not None
        if min_lat > max_lat or min_lon > max_lon:
            raise ValidationError("Invalid bounding box: min values must not exceed max values")
        bbox = (min_lat, min_lon, max_lat, max_lon)

    items, total, truncated = service.list_map_companies(session, filters, bbox=bbox)
    points = [CompanyMapPoint.model_validate(item) for item in items if item.latitude is not None and item.longitude is not None]
    return MapResponse(items=points, total=total, truncated=truncated)


@router.post("", response_model=CompanyDetail, status_code=status.HTTP_201_CREATED)
def create_company_endpoint(
    payload: CompanyCreate,
    session: Session = Depends(get_db),
) -> CompanyDetail:
    company = service.create_company(session, payload)
    return CompanyDetail.model_validate(company)


@router.get("/{company_id}", response_model=CompanyDetail)
def get_company_endpoint(
    company_id: int,
    session: Session = Depends(get_db),
) -> CompanyDetail:
    company = service.get_company_detail(session, company_id)
    return CompanyDetail.model_validate(company)


@router.patch("/{company_id}", response_model=CompanyDetail)
def update_company_endpoint(
    company_id: int,
    payload: CompanyUpdate,
    session: Session = Depends(get_db),
) -> CompanyDetail:
    company = service.get_company_detail(session, company_id)
    updated = service.update_company(session, company, payload)
    return CompanyDetail.model_validate(updated)


@router.delete("/{company_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def delete_company_endpoint(
    company_id: int,
    session: Session = Depends(get_db),
) -> Response:
    company = service.get_company_detail(session, company_id)
    service.delete_company(session, company)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{company_id}/verify", response_model=CompanyDetail)
def verify_company_endpoint(
    company_id: int,
    payload: VerifyCompanyRequest,
    session: Session = Depends(get_db),
) -> CompanyDetail:
    company = service.get_company_detail(session, company_id)
    updated = service.verify_company(session, company, payload)
    return CompanyDetail.model_validate(updated)


@router.post("/{company_id}/geocode", response_model=CompanyDetail)
def geocode_company_endpoint(
    company_id: int,
    payload: GeocodeCompanyRequest | None = None,
    session: Session = Depends(get_db),
) -> CompanyDetail:
    """Geocode the company address through the configured provider."""
    company = service.get_company_detail(session, company_id)
    updated = geocoding_service.geocode_company(session, company, payload)
    return CompanyDetail.model_validate(updated)


@router.post("/{company_id}/merge", response_model=CompanyDetail)
def merge_company_endpoint(
    company_id: int,
    payload: MergeCompanyRequest,
    session: Session = Depends(get_db),
) -> CompanyDetail:
    primary = service.get_company_detail(session, company_id)
    duplicate = service.get_company_detail(session, payload.duplicate_company_id)
    merged = merge_companies(session, primary, duplicate, source="manual_merge")
    session.commit()
    merged = service.get_company_detail(session, merged.id)
    return CompanyDetail.model_validate(merged)
