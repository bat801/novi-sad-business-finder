"""Geocoding service and API tests.

All provider requests are mocked with ``respx``; no test contacts a real
geocoding service.
"""

from __future__ import annotations

import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import SessionLocal
from app.models import Company, GeocodingCache
from app.services.geocoding import (
    GeocodingInvalidResponseError,
    GeocodingNoResultError,
    GeocodingUnavailableError,
    RequestThrottle,
    build_geocoding_query,
    classify_nominatim_accuracy,
    geocode_address,
    geocode_company,
    get_provider,
)

PUBLIC_IP = "93.184.216.34"
NOMINATIM_SEARCH = "https://nominatim.test/search"

NOMINATIM_BUILDING = [
    {
        "place_id": 990001,
        "licence": "Data © OpenStreetMap contributors, ODbL 1.0.",
        "osm_type": "way",
        "osm_id": 555001,
        "lat": "45.2551000",
        "lon": "19.8452000",
        "category": "building",
        "type": "commercial",
        "place_rank": 30,
        "addresstype": "building",
        "name": "Geo Firma DOO",
        "display_name": "Bulevar oslobođenja 12, Novi Sad, Serbia",
    }
]


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch):
    import app.core.security as security

    monkeypatch.setattr(security, "_default_resolver", lambda host, port: [PUBLIC_IP])


# --- Unit tests -----------------------------------------------------------------


def test_build_geocoding_query_adds_city_and_country_once():
    assert build_geocoding_query("Bulevar Oslobođenja 12", "Novi Sad") == (
        "Bulevar Oslobođenja 12, Novi Sad, Serbia"
    )
    assert build_geocoding_query("Bulevar Oslobođenja 12, Novi Sad", "Novi Sad") == (
        "Bulevar Oslobođenja 12, Novi Sad, Serbia"
    )
    assert build_geocoding_query("Bulevar Oslobođenja 12, Novi Sad, Serbia", "Novi Sad") == (
        "Bulevar Oslobođenja 12, Novi Sad, Serbia"
    )
    assert build_geocoding_query("  ", "Novi Sad") == ""


def test_classify_nominatim_accuracy_is_conservative():
    # Geocoded results are never labelled "exact".
    assert classify_nominatim_accuracy({"category": "building", "type": "yes"}) == "building"
    assert classify_nominatim_accuracy({"category": "office", "type": "company"}) == "building"
    assert classify_nominatim_accuracy({"category": "amenity", "type": "restaurant"}) == "building"
    assert classify_nominatim_accuracy({"category": "highway", "type": "residential"}) == "street"
    assert classify_nominatim_accuracy({"category": "place", "type": "city"}) == "approximate"
    assert classify_nominatim_accuracy({"category": "boundary", "type": "administrative"}) == (
        "approximate"
    )
    assert classify_nominatim_accuracy({"category": "unknown", "type": "mystery"}) == "unknown"
    assert classify_nominatim_accuracy({"addresstype": "house", "type": "house"}) == "building"


def test_request_throttle_enforces_minimum_interval():
    clock = {"now": 100.0}
    sleeps: list[float] = []

    def monotonic() -> float:
        return clock["now"]

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock["now"] += seconds

    throttle = RequestThrottle()
    assert throttle.wait(1.0, sleep=sleep, monotonic=monotonic) == 0.0
    clock["now"] += 0.25
    delay = throttle.wait(1.0, sleep=sleep, monotonic=monotonic)
    assert delay == pytest.approx(0.75)
    assert sleeps == [pytest.approx(0.75)]
    # No sleep when the interval already elapsed or is disabled.
    clock["now"] += 5.0
    assert throttle.wait(1.0, sleep=sleep, monotonic=monotonic) == 0.0
    assert throttle.wait(0.0, sleep=sleep, monotonic=monotonic) == 0.0
    assert len(sleeps) == 1


def test_get_provider_rejects_unsupported_provider_and_unsafe_url():
    from app.core.config import Settings

    with pytest.raises(AppError) as excinfo:
        get_provider(Settings(geocoder_provider="paid-provider"))
    assert excinfo.value.status_code == 500
    assert excinfo.value.code == "configuration_error"

    with pytest.raises(AppError) as excinfo:
        get_provider(
            Settings(geocoder_provider="nominatim", nominatim_base_url="http://127.0.0.1:9999")
        )
    assert excinfo.value.code == "configuration_error"


# --- Provider client (mocked HTTP) ----------------------------------------------


def test_nominatim_client_parses_result_and_respects_policy():
    from app.core.config import Settings

    provider = get_provider(
        Settings(
            geocoder_provider="nominatim",
            nominatim_base_url="https://nominatim.test",
            geocoder_rate_limit_seconds=0,
            geocoder_timeout_seconds=3,
        ),
        throttle=RequestThrottle(),
    )
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(NOMINATIM_SEARCH).mock(
            return_value=httpx.Response(200, json=NOMINATIM_BUILDING)
        )
        result = provider.geocode("Bulevar oslobođenja 12, Novi Sad, Serbia")
    assert route.called
    request = route.calls.last.request
    assert request.headers["user-agent"].startswith("novi-sad-business-finder")
    assert request.headers["accept"] == "application/json"
    assert request.url.params["format"] == "jsonv2"
    assert request.url.params["limit"] == "1"
    assert request.url.params["countrycodes"] == "rs"
    assert request.url.params["q"] == "Bulevar oslobođenja 12, Novi Sad, Serbia"

    assert result.latitude == pytest.approx(45.2551)
    assert result.longitude == pytest.approx(19.8452)
    assert result.normalized_address == "Bulevar oslobođenja 12, Novi Sad, Serbia"
    assert result.accuracy == "building"


def test_nominatim_client_rejects_html_error_page_with_200():
    from app.core.config import Settings

    provider = get_provider(
        Settings(
            geocoder_provider="nominatim",
            nominatim_base_url="https://nominatim.test",
            geocoder_rate_limit_seconds=0,
        ),
        throttle=RequestThrottle(),
    )
    with respx.mock(assert_all_called=True) as mock:
        mock.get(NOMINATIM_SEARCH).mock(
            return_value=httpx.Response(
                200, text="<html><body>Rate limited</body></html>", headers={"content-type": "text/html"}
            )
        )
        with pytest.raises(GeocodingInvalidResponseError) as excinfo:
            provider.geocode("Bulevar oslobođenja 12, Novi Sad, Serbia")
    assert excinfo.value.code == "geocoder_invalid_response"

    with respx.mock(assert_all_called=True) as mock:
        mock.get(NOMINATIM_SEARCH).mock(
            return_value=httpx.Response(
                200, text="<html>not json</html>", headers={"content-type": "application/json"}
            )
        )
        with pytest.raises(GeocodingInvalidResponseError):
            provider.geocode("Bulevar oslobođenja 12, Novi Sad, Serbia")

    with respx.mock(assert_all_called=True) as mock:
        mock.get(NOMINATIM_SEARCH).mock(
            return_value=httpx.Response(
                302, headers={"location": "https://elsewhere.test/", "content-type": "application/json"}
            )
        )
        with pytest.raises(GeocodingInvalidResponseError):
            provider.geocode("Bulevar oslobođenja 12, Novi Sad, Serbia")


def test_nominatim_client_handles_unavailable_and_no_result():
    from app.core.config import Settings

    provider = get_provider(
        Settings(
            geocoder_provider="nominatim",
            nominatim_base_url="https://nominatim.test",
            geocoder_rate_limit_seconds=0,
            geocoder_timeout_seconds=3,
        ),
        throttle=RequestThrottle(),
    )
    with respx.mock(assert_all_called=True) as mock:
        mock.get(NOMINATIM_SEARCH).mock(return_value=httpx.Response(503, text="busy"))
        with pytest.raises(GeocodingUnavailableError) as excinfo:
            provider.geocode("Bulevar oslobođenja 12, Novi Sad, Serbia")
    assert excinfo.value.status_code == 503
    assert excinfo.value.code == "geocoder_unavailable"

    with respx.mock(assert_all_called=True) as mock:
        mock.get(NOMINATIM_SEARCH).mock(side_effect=httpx.ConnectTimeout("timeout"))
        with pytest.raises(GeocodingUnavailableError):
            provider.geocode("Bulevar oslobođenja 12, Novi Sad, Serbia")

    with respx.mock(assert_all_called=True) as mock:
        mock.get(NOMINATIM_SEARCH).mock(return_value=httpx.Response(200, json=[]))
        with pytest.raises(GeocodingNoResultError) as excinfo:
            provider.geocode("Nowhere 999, Novi Sad, Serbia")
    assert excinfo.value.status_code == 422


# --- Service + API --------------------------------------------------------------


def _mock_search(mock: respx.Router, payload: list[dict] | None = None) -> None:
    mock.get(NOMINATIM_SEARCH).mock(
        return_value=httpx.Response(200, json=NOMINATIM_BUILDING if payload is None else payload)
    )


def _insert_district(name: str, west: float, south: float, east: float, north: float) -> int:
    from geoalchemy2.elements import WKTElement

    from app.models import District

    ring = f"{west} {south}, {east} {south}, {east} {north}, {west} {north}, {west} {south}"
    with SessionLocal() as session:
        district = District(
            name=name,
            city="Novi Sad",
            boundary_source="test fixture",
            geographic_boundary=WKTElement(f"MULTIPOLYGON((({ring})))", srid=4326, extended=True),
        )
        session.add(district)
        session.commit()
        return district.id


def test_geocode_endpoint_updates_location_metadata_and_district(client):
    district_id = _insert_district("Centar", 19.83, 45.24, 19.86, 45.27)
    company = client.post(
        "/api/companies",
        json={
            "name": "Geo Firma DOO",
            "address": "Bulevar Oslobođenja 12, Novi Sad",
            "description": "Software development company",
        },
    ).json()
    company_id = company["id"]
    assert company["latitude"] is None
    assert company["normalized_address"] is None

    with respx.mock(assert_all_called=True) as mock:
        _mock_search(mock)
        response = client.post(f"/api/companies/{company_id}/geocode")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["latitude"] == pytest.approx(45.2551)
    assert data["longitude"] == pytest.approx(19.8452)
    assert data["location_accuracy"] == "building"
    assert data["location_source"] == "geocoder:nominatim"
    assert data["geocoding_provider"] == "nominatim"
    assert data["normalized_address"] == "Bulevar oslobođenja 12, Novi Sad, Serbia"
    assert data["geocoded_at"] is not None
    assert data["district_id"] == district_id
    assert data["district_name"] == "Centar"
    # Geocoded fields never claim exact accuracy and are not manual edits.
    assert data["location_accuracy"] != "exact"
    assert "latitude" not in data["manual_fields"]

    history_fields = [entry["field_name"] for entry in data["verification_history"]]
    assert "location" in history_fields
    assert "location_accuracy" in history_fields
    assert "normalized_address" in history_fields
    assert "district_id" in history_fields
    location_entry = next(
        entry for entry in data["verification_history"] if entry["field_name"] == "location"
    )
    assert location_entry["verification_source"] == "geocoder:nominatim"
    assert "building" in location_entry["note"]

    map_points = client.get("/api/companies/map").json()
    assert map_points["total"] == 1
    assert map_points["items"][0]["location_accuracy"] == "building"
    assert map_points["items"][0]["district_id"] == district_id


def test_geocode_caches_results_and_reports_errors(client, monkeypatch):
    first = client.post(
        "/api/companies",
        json={"name": "Prva Geo Firma", "address": "Bulevar Oslobođenja 12, Novi Sad"},
    ).json()
    second = client.post(
        "/api/companies",
        json={
            "name": "Druga Geo Firma",
            "address": "Bulevar Oslobođenja 12, Novi Sad",
            "allow_duplicate": True,
        },
    ).json()

    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(NOMINATIM_SEARCH).mock(
            return_value=httpx.Response(200, json=NOMINATIM_BUILDING)
        )
        assert client.post(f"/api/companies/{first['id']}/geocode").status_code == 200
        assert client.post(f"/api/companies/{second['id']}/geocode").status_code == 200
    assert route.call_count == 1

    with SessionLocal() as session:
        cached = session.scalar(select(func.count()).select_from(GeocodingCache))
        assert cached == 1
        row = session.scalar(select(GeocodingCache))
        assert row is not None
        assert row.provider == "nominatim"
        assert row.accuracy == "building"
        assert row.raw_response["display_name"] == "Bulevar oslobođenja 12, Novi Sad, Serbia"

    # A different address hits the provider again.
    third = client.post(
        "/api/companies",
        json={"name": "Treća Geo Firma", "address": "Futoška 5, Novi Sad"},
    ).json()
    with respx.mock(assert_all_called=True) as mock:
        _mock_search(mock, [])
        response = client.post(f"/api/companies/{third['id']}/geocode")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "geocoding_no_result"

    with respx.mock(assert_all_called=True) as mock:
        mock.get(NOMINATIM_SEARCH).mock(
            return_value=httpx.Response(
                200, text="<html>error</html>", headers={"content-type": "text/html"}
            )
        )
        response = client.post(f"/api/companies/{third['id']}/geocode")
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "geocoder_invalid_response"
    assert "not parsed" in response.json()["error"]["message"]

    with respx.mock(assert_all_called=True) as mock:
        mock.get(NOMINATIM_SEARCH).mock(return_value=httpx.Response(503, text="busy"))
        response = client.post(f"/api/companies/{third['id']}/geocode")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "geocoder_unavailable"

    # Company without an address returns a validation error before any HTTP call.
    no_address = client.post("/api/companies", json={"name": "Firma bez adrese"}).json()
    response = client.post(f"/api/companies/{no_address['id']}/geocode")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "address_required"

    # Unsupported provider is a configuration error, not an external call.
    settings = get_settings()
    monkeypatch.setattr(settings, "geocoder_provider", "unsupported")
    response = client.post(f"/api/companies/{no_address['id']}/geocode", json={"address": "Futoška 1"})
    # Address supplied in the request is validated before the provider is built,
    # so this request must fail on the unsupported provider.
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "configuration_error"


def test_geocode_protects_manual_location_and_supports_override(client):
    company = client.post(
        "/api/companies",
        json={
            "name": "Ručno Postavljena Firma",
            "address": "Bulevar Oslobođenja 12, Novi Sad",
            "latitude": 45.251,
            "longitude": 19.841,
            "location_accuracy": "building",
        },
    ).json()
    assert company["location_source"] == "manual"
    company_id = company["id"]

    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(NOMINATIM_SEARCH).mock(
            return_value=httpx.Response(200, json=NOMINATIM_BUILDING)
        )
        response = client.post(f"/api/companies/{company_id}/geocode")
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "location_manual_override"
    assert "location" in error["details"]["manual_fields"]
    assert route.call_count == 0

    with respx.mock(assert_all_called=True) as mock:
        _mock_search(mock)
        response = client.post(
            f"/api/companies/{company_id}/geocode", json={"overwrite_manual": True}
        )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["latitude"] == pytest.approx(45.2551)
    assert data["longitude"] == pytest.approx(19.8452)
    assert data["location_source"] == "geocoder:nominatim"
    assert data["location_accuracy"] == "building"
    for field in ("location", "location_accuracy", "location_source"):
        assert field not in data["manual_fields"]


def test_geocode_can_supply_or_replace_address(client):
    company = client.post("/api/companies", json={"name": "Firma bez adrese"}).json()
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(NOMINATIM_SEARCH).mock(
            return_value=httpx.Response(200, json=NOMINATIM_BUILDING)
        )
        response = client.post(
            f"/api/companies/{company['id']}/geocode",
            json={"address": "  Bulevar Oslobođenja 12  "},
        )
    assert response.status_code == 200, response.text
    assert route.calls.last.request.url.params["q"] == "Bulevar Oslobođenja 12, Novi Sad, Serbia"
    data = response.json()
    assert data["address"] == "Bulevar Oslobođenja 12"
    assert "address" in data["manual_fields"]
    history = {entry["field_name"]: entry for entry in data["verification_history"]}
    assert history["address"]["old_value"] is None
    assert history["address"]["new_value"] == "Bulevar Oslobođenja 12"


def test_address_change_clears_geocoded_location_and_metadata(client):
    company = client.post(
        "/api/companies",
        json={"name": "Promena Adrese DOO", "address": "Bulevar Oslobođenja 12, Novi Sad"},
    ).json()
    with respx.mock(assert_all_called=True) as mock:
        _mock_search(mock)
        geocoded = client.post(f"/api/companies/{company['id']}/geocode").json()
    assert geocoded["normalized_address"] is not None
    assert geocoded["geocoding_provider"] == "nominatim"

    # Editing the address invalidates the stale geocoder-derived location.
    patched = client.patch(
        f"/api/companies/{company['id']}", json={"address": "Futoška 5, Novi Sad"}
    )
    assert patched.status_code == 200, patched.text
    data = patched.json()
    assert data["address"] == "Futoška 5, Novi Sad"
    assert data["latitude"] is None
    assert data["longitude"] is None
    assert data["location_accuracy"] == "unknown"
    assert data["location_source"] is None
    assert data["normalized_address"] is None
    assert data["geocoding_provider"] is None
    assert data["geocoded_at"] is None

    # A manually corrected location is preserved when only the address changes.
    manual = client.post(
        "/api/companies",
        json={
            "name": "Ručna Lokacija DOO",
            "address": "Bulevar Oslobođenja 12, Novi Sad",
            "latitude": 45.251,
            "longitude": 19.841,
            "location_accuracy": "building",
        },
    ).json()
    patched_manual = client.patch(
        f"/api/companies/{manual['id']}", json={"address": "Futoška 5, Novi Sad"}
    ).json()
    assert patched_manual["latitude"] == pytest.approx(45.251)
    assert patched_manual["location_accuracy"] == "building"
    assert patched_manual["location_source"] == "manual"


def test_geocode_address_service_cache_and_rounding(db_session):
    with respx.mock(assert_all_called=True) as mock:
        _mock_search(mock)
        first = geocode_address(db_session, "Bulevar Oslobođenja 12", city="Novi Sad")
        second = geocode_address(db_session, "Bulevar Oslobođenja 12", city="Novi Sad")
    assert first.cached is False
    assert second.cached is True
    assert first.latitude == second.latitude == pytest.approx(45.2551)
    assert first.accuracy == "building"
    assert second.provider == "nominatim"
