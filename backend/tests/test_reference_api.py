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
