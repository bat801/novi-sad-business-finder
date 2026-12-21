"""Geographic helpers: PostGIS point storage and district assignment."""

from __future__ import annotations

import math
from typing import Any

from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.models import Company, District
from app.models.enums import LocationAccuracy

LOCATION_ACCURACY_VALUES = {item.value for item in LocationAccuracy}


def validate_coordinates(latitude: float | None, longitude: float | None) -> tuple[float, float] | None:
    if latitude is None and longitude is None:
        return None
    if latitude is None or longitude is None:
        raise ValidationError("Both latitude and longitude must be provided together")
    if not (-90 <= latitude <= 90):
        raise ValidationError("Latitude must be between -90 and 90")
    if not (-180 <= longitude <= 180):
        raise ValidationError("Longitude must be between -180 and 180")
    return float(latitude), float(longitude)


def set_company_location(
    company: Company,
    latitude: float,
    longitude: float,
    *,
    accuracy: str | None = None,
    source: str | None = None,
) -> None:
    coords = validate_coordinates(latitude, longitude)
    assert coords is not None
    lat, lon = coords
    company.latitude = round(lat, 7)
    company.longitude = round(lon, 7)
    # extended WKT includes the SRID so it can be cast to PostGIS geography.
    company.location = WKTElement(f"POINT({lon} {lat})", srid=4326, extended=True)
    if accuracy is not None:
        if accuracy not in LOCATION_ACCURACY_VALUES:
            raise ValidationError(f"Unsupported location accuracy: {accuracy}")
        company.location_accuracy = accuracy
    elif company.location_accuracy == LocationAccuracy.UNKNOWN.value:
        company.location_accuracy = LocationAccuracy.APPROXIMATE.value
    if source is not None:
        company.location_source = source
    # Any new point makes previous geocoding provenance stale; the geocoding
    # service sets fresh metadata right after calling this helper.
    company.normalized_address = None
    company.geocoding_provider = None
    company.geocoded_at = None


def clear_company_location(company: Company) -> None:
    company.latitude = None
    company.longitude = None
    company.location = None
    company.location_accuracy = LocationAccuracy.UNKNOWN.value
    company.location_source = None
    company.normalized_address = None
    company.geocoding_provider = None
    company.geocoded_at = None


def assign_district_by_coordinates(session: Session, company: Company) -> District | None:
    """Assign the smallest containing district polygon; clear if none contains the point."""
    if company.latitude is None or company.longitude is None:
        return None
    point = func.ST_SetSRID(func.ST_MakePoint(company.longitude, company.latitude), 4326)
    stmt = (
        select(District)
        .where(
            District.city == (company.city or "Novi Sad"),
            District.geographic_boundary.isnot(None),
            func.ST_Contains(District.geographic_boundary, point),
        )
        .order_by(func.ST_Area(District.geographic_boundary))
        .limit(1)
    )
    district = session.scalar(stmt)
    company.district_id = district.id if district is not None else None
    return district


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))
