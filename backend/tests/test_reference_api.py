"""API tests for reference data endpoints (sources and districts)."""

from __future__ import annotations

from geoalchemy2.elements import WKTElement

from app.db.session import SessionLocal
from app.models import District


def test_sources_list_and_company_counts(client):
    response = client.get("/api/sources")
    assert response.status_code == 200
    sources = response.json()
    assert len(sources) == 7
    assert {source["source_type"] for source in sources} == {
        "osm",
        "website",
        "apr",
        "directory",
        "manual",
        "import",
        "fixture",
    }
    assert all(source["company_count"] == 0 for source in sources)
    assert all(source["description"] for source in sources)
    manual = next(source for source in sources if source["name"] == "Manual entry")
    assert manual["reliability_level"] == "high"

    client.post("/api/companies", json={"name": "Prva Firma"})
    client.post("/api/companies", json={"name": "Druga Firma"})
    sources = client.get("/api/sources").json()
    manual = next(source for source in sources if source["name"] == "Manual entry")
    assert manual["company_count"] == 2
    assert all(
        source["company_count"] == 0 for source in sources if source["name"] != "Manual entry"
    )


def test_districts_list_and_company_assignment(client):
    assert client.get("/api/districts").json() == []

    with SessionLocal() as session:
        district = District(
            name="Centar",
            city="Novi Sad",
            geographic_boundary=WKTElement(
                "MULTIPOLYGON(((19.84 45.25, 19.85 45.25, 19.85 45.26, 19.84 45.26, 19.84 45.25)))",
                srid=4326,
                extended=True,
            ),
            boundary_source="test fixture",
        )
        session.add(district)
        session.commit()
        district_id = district.id

    districts = client.get("/api/districts").json()
    assert len(districts) == 1
    assert districts[0]["id"] == district_id
    assert districts[0]["name"] == "Centar"
    assert districts[0]["has_boundary"] is True
    assert districts[0]["company_count"] == 0

    inside = client.post(
        "/api/companies",
        json={"name": "Firma u Centru", "latitude": 45.2551, "longitude": 19.8452},
    ).json()
    assert inside["district_id"] == district_id
    assert inside["district_name"] == "Centar"
    outside = client.post(
        "/api/companies",
        json={"name": "Firma van Centra", "latitude": 45.20, "longitude": 19.70},
    ).json()
    assert outside["district_id"] is None
    assert outside["district_name"] is None

    districts = client.get("/api/districts").json()
    assert districts[0]["company_count"] == 1

    geojson = client.get("/api/districts/geojson")
    assert geojson.status_code == 200
    collection = geojson.json()
    assert collection["type"] == "FeatureCollection"
    assert len(collection["features"]) == 1
    feature = collection["features"][0]
    assert feature["type"] == "Feature"
    assert feature["id"] == district_id
    assert feature["properties"]["id"] == district_id
    assert feature["properties"]["name"] == "Centar"
    assert feature["properties"]["city"] == "Novi Sad"
    assert feature["properties"]["boundary_source"] == "test fixture"
    assert feature["properties"]["company_count"] == 1
    assert feature["geometry"]["type"] == "MultiPolygon"
    assert feature["geometry"]["coordinates"]


def test_seed_districts_loads_real_osm_boundaries_and_geojson(client):
    from sqlalchemy import func, select, text

    from app.db import seed as seed_module

    with SessionLocal() as session:
        created = seed_module.seed_districts(session)
        assert created == 31
        # Re-running refreshes existing rows without duplicating them.
        assert seed_module.seed_districts(session) == 0
        assert session.scalar(select(func.count()).select_from(District)) == 31
        valid = session.scalar(
            text(
                "SELECT count(*) FROM districts WHERE geographic_boundary IS NOT NULL "
                "AND ST_IsValid(geographic_boundary) "
                "AND GeometryType(geographic_boundary) = 'MULTIPOLYGON' "
                "AND ST_SRID(geographic_boundary) = 4326"
            )
        )
        assert valid == 31
        sources = session.scalars(select(District.boundary_source).distinct()).all()
        assert sources == ["OpenStreetMap via Nominatim (ODbL 1.0)"]
        names = set(session.scalars(select(District.name)).all())
        assert {"Liman", "Telep", "Podbara", "Veternik", "Petrovaradin"} <= names

    geojson = client.get("/api/districts/geojson")
    assert geojson.status_code == 200
    collection = geojson.json()
    assert len(collection["features"]) == 31
    assert all(feature["geometry"]["type"] == "MultiPolygon" for feature in collection["features"])
    assert all(feature["geometry"]["coordinates"] for feature in collection["features"])
    assert all(feature["properties"]["company_count"] == 0 for feature in collection["features"])

    # A company placed on the surface of a seeded polygon receives a district,
    # appears in district filtering and is counted in the GeoJSON feed.
    with SessionLocal() as session:
        name, lat, lon = session.execute(
            text(
                "SELECT name, ST_Y(ST_PointOnSurface(geographic_boundary)), "
                "ST_X(ST_PointOnSurface(geographic_boundary)) "
                "FROM districts ORDER BY name LIMIT 1"
            )
        ).one()
    created_company = client.post(
        "/api/companies",
        json={"name": "Firma u naselju", "latitude": lat, "longitude": lon},
    ).json()
    assert created_company["district_id"] is not None
    district_id = created_company["district_id"]
    filtered = client.get(f"/api/companies?district_id={district_id}").json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["id"] == created_company["id"]

    features = client.get("/api/districts/geojson").json()["features"]
    counted = next(feature for feature in features if feature["properties"]["id"] == district_id)
    assert counted["properties"]["company_count"] == 1
    assert sum(feature["properties"]["company_count"] for feature in features) == 1
    assert name
