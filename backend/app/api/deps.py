"""Shared API dependencies for query parameter parsing."""

from __future__ import annotations

from datetime import datetime

from fastapi import Query

from app.core.config import get_settings
from app.core.errors import ValidationError
from app.services.companies import DEFAULT_PAGE_SIZE, CompanyFilters


def split_multi(values: list[str] | None) -> list[str]:
    result: list[str] = []
    for value in values or []:
        for part in str(value).split(","):
            part = part.strip()
            if part and part not in result:
                result.append(part)
    return result


def get_company_filters(
    q: str | None = Query(default=None, max_length=200),
    category: list[str] | None = Query(default=None),
    district_id: int | None = Query(default=None),
    source_id: int | None = Query(default=None),
    has_email: bool | None = Query(default=None),
    has_phone: bool | None = Query(default=None),
    has_website: bool | None = Query(default=None),
    has_location: bool | None = Query(default=None),
    verification_status: list[str] | None = Query(default=None),
    needs_review: bool | None = Query(default=None),
    min_quality: float | None = Query(default=None, ge=0, le=100),
    max_quality: float | None = Query(default=None, ge=0, le=100),
    discovered_from: datetime | None = Query(default=None),
    discovered_to: datetime | None = Query(default=None),
    sort_by: str = Query(default="quality"),
    sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int | None = Query(default=None, ge=1),
) -> CompanyFilters:
    settings = get_settings()
    if min_quality is not None and max_quality is not None and min_quality > max_quality:
        raise ValidationError("min_quality cannot be greater than max_quality")
    if discovered_from is not None and discovered_to is not None and discovered_from > discovered_to:
        raise ValidationError("discovered_from cannot be later than discovered_to")
    effective_page_size = page_size or DEFAULT_PAGE_SIZE
    if effective_page_size > settings.max_page_size:
        effective_page_size = settings.max_page_size
    return CompanyFilters(
        q=q.strip() if q and q.strip() else None,
        categories=split_multi(category),
        district_id=district_id,
        source_id=source_id,
        has_email=has_email,
        has_phone=has_phone,
        has_website=has_website,
        has_location=has_location,
        verification_statuses=split_multi(verification_status),
        needs_review=needs_review,
        min_quality=min_quality,
        max_quality=max_quality,
        discovered_from=discovered_from,
        discovered_to=discovered_to,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=effective_page_size,
    )


def parse_ids(values: list[str] | None) -> list[int]:
    raw_parts = split_multi(values)
    ids: list[int] = []
    for part in raw_parts:
        try:
            identifier = int(part)
        except ValueError as exc:
            raise ValidationError(f"Invalid company id '{part}' in ids parameter") from exc
        if identifier <= 0:
            raise ValidationError(f"Invalid company id '{part}' in ids parameter")
        if identifier not in ids:
            ids.append(identifier)
    return ids
