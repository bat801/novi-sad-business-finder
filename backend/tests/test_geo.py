"""Database tests for PostGIS point storage and district assignment."""

from __future__ import annotations

import pytest
from geoalchemy2.elements import WKTElement
from sqlalchemy import select, text

from app.core.errors import ValidationError
from app.models import Company, District
from app.services.geo import (
    assign_district_by_coordinates,
    clear_company_location,
    haversine_m,
    set_company_location,
    validate_coordinates,
)


def _polygon(points: list[tuple[float, float]]) -> WKTElement:
    coords = points + [points[0]]
    ring = ", ".join(f"{lon} {lat}" for lon, lat in coords)
    return WKTElement(f"MULTIPOLYGON((({ring})))", srid=4326, extended=True)


def _make_district(session, name: str, points: list[tuple[float, float]]) -> District:
    district = District(name=name, city="Novi Sad", boundary_source="test fixture")
    district.geographic_boundary = _polygon(points)
    session.add(district)
    session.flush()
    return district


def test_geography_roundtrip_and_smallest_district_assignment(db_session):
    big = _make_district(
        db_session,
        "Novi Sad (test area)",
        [(19.80, 45.24), (19.86, 45.24), (19.86, 45.29), (19.80, 45.29)],
    )
    small = _make_district(
        db_session,
        "Centar (test area)",
        [(19.83, 45.26), (19.84, 45.26), (19.84, 45.27), (19.83, 45.27)],
    )

    company = Company(name="Geo Test", normalized_name="geo test", city="Novi Sad")
    db_session.add(company)
    db_session.flush()

    set_company_location(company, 45.2671, 19.8335, accuracy="exact", source="test")
    assigned = assign_district_by_coordinates(db_session, company)
    assert assigned is not None and assigned.id == small.id
    assert company.district_id == small.id
    assert company.location_accuracy == "exact"
    assert company.location_source == "test"
    db_session.commit()

    db_session.expire_all()
    row = db_session.execute(
        text(
            "SELECT ST_X(location::geometry), ST_Y(location::geometry), "
            "ST_SRID(location::geometry) FROM companies WHERE id = :id"
        ),
        {"id": company.id},
    ).one()
    assert row[0] == pytest.approx(19.8335, abs=1e-6)
    assert row[1] == pytest.approx(45.2671, abs=1e-6)
    assert row[2] == 4326

    loaded = db_session.scalar(select(Company).where(Company.id == company.id))
    assert loaded is not None
    assert loaded.latitude == pytest.approx(45.2671)
    assert loaded.longitude == pytest.approx(19.8335)
    assert loaded.district_id == small.id

    # Moving the point outside of every polygon clears the district.
    set_company_location(loaded, 45.20, 19.72, accuracy="street", source="test")
    assert assign_district_by_coordinates(db_session, loaded) is None
    assert loaded.district_id is None
    db_session.commit()

    # Clearing removes the PostGIS geography as well.
    clear_company_location(loaded)
    assert loaded.location is None
    assert loaded.location_accuracy == "unknown"
    db_session.commit()
    db_session.expire_all()
    raw_location = db_session.execute(
        text("SELECT location::text FROM companies WHERE id = :id"), {"id": company.id}
    ).scalar()
    assert raw_location is None
    assert big.id != small.id


def test_validate_coordinates_rejects_bad_input():
    assert validate_coordinates(None, None) is None
    assert validate_coordinates(45.25, 19.84) == (45.25, 19.84)
    with pytest.raises(ValidationError):
        validate_coordinates(45.25, None)
    with pytest.raises(ValidationError):
        validate_coordinates(None, 19.84)
    with pytest.raises(ValidationError):
        validate_coordinates(91.0, 19.84)
    with pytest.raises(ValidationError):
        validate_coordinates(-91.0, 19.84)
    with pytest.raises(ValidationError):
        validate_coordinates(45.25, 181.0)
    with pytest.raises(ValidationError):
        validate_coordinates(45.25, -181.0)


def test_set_company_location_rejects_unknown_accuracy():
    company = Company(name="Geo Test", normalized_name="geo test", city="Novi Sad")
    with pytest.raises(ValidationError):
        set_company_location(company, 45.25, 19.84, accuracy="rooftop", source="test")


def test_haversine_distance():
    assert haversine_m(45.2671, 19.8335, 45.2671, 19.8335) == pytest.approx(0, abs=1e-6)
    one_degree_lat = haversine_m(45.0, 19.8, 46.0, 19.8)
    assert 111_000 < one_degree_lat < 111_400
    longitude_step = haversine_m(45.2671, 19.8335, 45.2671, 19.8435)
    assert 750 < longitude_step < 820
    assert haversine_m(45.2671, 19.8335, 45.2671, 19.8435) == pytest.approx(
        haversine_m(45.2671, 19.8435, 45.2671, 19.8335)
    )
