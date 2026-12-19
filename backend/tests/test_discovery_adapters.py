"""Unit tests for discovery adapters, fetch client and adapter registry.

Network-backed adapters are exercised through ``respx`` mocks only; no test
contacts a real public endpoint.
"""

from __future__ import annotations

import httpx
import pytest
import respx

from app.core.config import Settings, get_settings
from app.db.seed import BUILTIN_SOURCES
from app.discovery.apr import (
    APRAdapter,
    classify_activity_code,
    parse_apr_payload,
)
from app.discovery.base import (
    AdapterError,
    AdapterFetchError,
    AdapterUnavailableError,
    DiscoveryRequest,
)
from app.discovery.directory import BusinessDirectoryAdapter
from app.discovery.fetching import PoliteJsonClient
from app.discovery.fixture import FixtureAdapter, load_fixture_records
from app.discovery.osm import (
    OverpassAdapter,
    build_overpass_query,
    parse_overpass_payload,
)
from app.discovery.registry import AdapterRegistry, build_default_registry, registry
from app.models.enums import ContactType


def _request(
    categories: tuple[str, ...] = ("it", "logistics"),
    *,
    city: str = "Novi Sad",
) -> DiscoveryRequest:
    return DiscoveryRequest(
        target_city=city,
        categories=categories,
        bbox=(45.195, 19.70, 45.335, 19.97),
    )


# --- OpenStreetMap / Overpass -------------------------------------------------


def test_overpass_query_contains_category_selectors_and_bbox():
    query = build_overpass_query((45.1, 19.2, 45.3, 19.4), ("it",), timeout_seconds=30)
    assert query.startswith("[out:json][timeout:30];")
    assert 'nwr["office"~"^(' in query
    assert 'nwr["craft"~"^(' in query
    assert 'nwr["shop"~"^(' in query
    assert "industrial" not in query
    assert '["name"]' in query
    assert "(45.100000,19.200000,45.300000,19.400000)" in query
    assert query.endswith("out center tags;")

    both = build_overpass_query((45.1, 19.2, 45.3, 19.4), ("it", "logistics"))
    assert 'nwr["industrial"~"^(' in both
    assert 'nwr["building"~"^(warehouse)$"]' in both

    with pytest.raises(AdapterError) as excinfo:
        build_overpass_query((45.1, 19.2, 45.3, 19.4), ("other",))
    assert excinfo.value.code == "unsupported_categories"


def test_parse_overpass_payload_maps_elements_contacts_and_skips_bad_rows():
    payload = {
        "elements": [
            {
                "type": "node",
                "id": 101,
                "lat": 45.2551,
                "lon": 19.8452,
                "tags": {
                    "name": "Test Softver",
                    "office": "it",
                    "description": "Software studio",
                    "website": "www.test-softver.example",
                    "email": "office@test-softver.example; sales@test-softver.example",
                    "phone": "+381 21 111 222; +381 64 333 444",
                    "contact:facebook": "https://facebook.com/testsoftver",
                    "contact:instagram": "https://instagram.com/testsoftver",
                    "contact:linkedin": "https://linkedin.com/company/testsoftver",
                    "addr:street": "Bulevar Oslobođenja",
                    "addr:housenumber": "12",
                    "addr:postcode": "21000",
                    "addr:city": "Novi Sad",
                    "ref:rs:maticni_broj": "12345678",
                    "ref:rs:pib": "101234567",
                },
            },
            {
                "type": "way",
                "id": 202,
                "center": {"lat": 45.2602, "lon": 19.8503},
                "tags": {
                    "name": "Test Logistika",
                    "office": "logistics",
                    "email": "dispatch@test-logistika.example",
                },
            },
            {
                "type": "relation",
                "id": 303,
                "center": {"lat": 45.2478, "lon": 19.8366},
                "tags": {
                    "name": "Test Kargo",
                    "building": "warehouse",
                    "addr:place": "Radna zona",
                    "addr:housenumber": "5",
                },
            },
            "not-an-object",
            {"type": "node", "id": 404, "lat": 45.0, "lon": 19.0, "tags": {"office": "it"}},
            {"type": "node", "id": 405, "tags": {"name": "Bez koordinata"}},
            {"type": "bogus", "id": 406, "lat": 45.0, "lon": 19.0, "tags": {"name": "X"}},
        ]
    }

    result = parse_overpass_payload(payload, request=_request())

    assert result.ignored_count == 4
    assert len(result.records) == 3
    assert any("Skipped 4" in warning for warning in result.warnings)

    node = result.records[0]
    assert node.name == "Test Softver"
    assert node.source_record_id == "node/101"
    assert node.source_url == "https://www.openstreetmap.org/node/101"
    assert node.latitude == pytest.approx(45.2551)
    assert node.longitude == pytest.approx(19.8452)
    assert node.location_accuracy == "building"
    assert node.website == "https://test-softver.example"
    assert node.registration_number == "12345678"
    assert node.tax_number == "101234567"
    assert node.address == "Bulevar Oslobođenja 12, 21000 Novi Sad"
    assert node.description == "Software studio"
    assert node.tags["office"] == "it"
    assert node.raw_data["osm_type"] == "node"
    contacts = {(contact.contact_type, contact.value) for contact in node.contacts}
    assert (ContactType.EMAIL.value, "office@test-softver.example") in contacts
    assert (ContactType.EMAIL.value, "sales@test-softver.example") in contacts
    assert (ContactType.PHONE.value, "+381 21 111 222") in contacts
    assert (ContactType.PHONE.value, "+381 64 333 444") in contacts
    assert (ContactType.FACEBOOK.value, "https://facebook.com/testsoftver") in contacts
    assert (ContactType.INSTAGRAM.value, "https://instagram.com/testsoftver") in contacts
    assert (ContactType.LINKEDIN.value, "https://linkedin.com/company/testsoftver") in contacts

    way = result.records[1]
    assert way.source_record_id == "way/202"
    assert way.source_url == "https://www.openstreetmap.org/way/202"
    assert way.city == "Novi Sad"

    relation = result.records[2]
    assert relation.source_record_id == "relation/303"
    assert relation.address == "Radna zona 5, Novi Sad"
    assert relation.contacts == []


def test_parse_overpass_payload_rejects_invalid_payloads_and_reports_remarks():
    request = _request()
    with pytest.raises(AdapterFetchError) as excinfo:
        parse_overpass_payload([], request=request)
    assert excinfo.value.code == "source_invalid_payload"

    with pytest.raises(AdapterFetchError) as excinfo:
        parse_overpass_payload({"remark": "runtime error"}, request=request)
    assert excinfo.value.code == "source_invalid_payload"
    assert "runtime error" in excinfo.value.message

    with pytest.raises(AdapterFetchError) as excinfo:
        parse_overpass_payload(
            {"elements": [], "remark": "query timed out"}, request=request
        )
    assert excinfo.value.code == "source_query_failed"
    assert "query timed out" in excinfo.value.message

    result = parse_overpass_payload(
        {
            "elements": [
                {
                    "type": "node",
                    "id": 1,
                    "lat": 45.25,
                    "lon": 19.84,
                    "tags": {"name": "Partial IT", "office": "it"},
                }
            ],
            "remark": "partial data",
        },
        request=request,
    )
    assert len(result.records) == 1
    assert any("partial data" in warning for warning in result.warnings)

    result = parse_overpass_payload(
        {"elements": []}, request=request, fetch_warnings=["rotated endpoint"]
    )
    assert result.warnings == ["rotated endpoint"]


def test_overpass_adapter_posts_query_and_parses_mocked_json():
    adapter = OverpassAdapter()
    settings = get_settings()
    assert adapter.is_available(settings) is True
    metadata = adapter.metadata(settings)
    assert metadata.adapter_id == "openstreetmap"
    assert metadata.is_available is True
    assert metadata.terms_url == "https://www.openstreetmap.org/copyright"

    with respx.mock(assert_all_called=True) as mock:
        route = mock.post("https://overpass-a.test/api/interpreter").mock(
            return_value=httpx.Response(
                200,
                json={
                    "elements": [
                        {
                            "type": "node",
                            "id": 7,
                            "lat": 45.25,
                            "lon": 19.84,
                            "tags": {"name": "Mock IT", "office": "it"},
                        }
                    ]
                },
            )
        )
        result = adapter.discover(_request(("it",)))
        assert route.called
        assert route.calls[0].request.headers["content-type"].startswith(
            "application/x-www-form-urlencoded"
        )
        assert "out%3Ajson" in route.calls[0].request.content.decode()
        assert result.records[0].name == "Mock IT"


# --- Polite JSON client -------------------------------------------------------


def _client(**overrides) -> PoliteJsonClient:
    values = {
        "endpoints": ["https://source-a.test/data", "https://source-b.test/data"],
        "timeout_seconds": 5,
        "max_retries": 1,
        "backoff_seconds": 0,
        "min_interval_seconds": 0,
        "max_response_bytes": 1_000_000,
        "user_agent": "test-agent",
    }
    values.update(overrides)
    return PoliteJsonClient(**values)


def test_polite_client_rotates_endpoint_after_retryable_failure():
    with respx.mock(assert_all_called=True) as mock:
        first = mock.get("https://source-a.test/data").mock(
            return_value=httpx.Response(
                502,
                text="<html>bad gateway</html>",
                headers={"content-type": "text/html"},
            )
        )
        second = mock.get("https://source-b.test/data").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        result = _client().get_json()
    assert first.call_count == 1
    assert second.call_count == 1
    assert result.data == {"ok": True}
    assert result.attempts == 2
    assert result.endpoint == "https://source-b.test/data"
    assert any("attempt 2" in warning for warning in result.warnings)


def test_polite_client_rejects_html_and_invalid_json_without_parsing():
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://source-a.test/data").mock(
            return_value=httpx.Response(
                200,
                text="<html>maintenance</html>",
                headers={"content-type": "text/html"},
            )
        )
        mock.get("https://source-b.test/data").mock(
            return_value=httpx.Response(
                200,
                text="<html>maintenance</html>",
                headers={"content-type": "text/html"},
            )
        )
        with pytest.raises(AdapterFetchError) as excinfo:
            _client().get_json()
    assert excinfo.value.code == "source_request_failed"
    assert "unexpected content type" in excinfo.value.message
    assert "<html>" not in excinfo.value.message

    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://source-a.test/data").mock(
            return_value=httpx.Response(
                200,
                text="{not valid json",
                headers={"content-type": "application/json"},
            )
        )
        mock.get("https://source-b.test/data").mock(
            return_value=httpx.Response(
                200,
                text="{not valid json",
                headers={"content-type": "application/json"},
            )
        )
        with pytest.raises(AdapterFetchError) as excinfo:
            _client().get_json()
    assert excinfo.value.code == "source_request_failed"
    assert "not valid JSON" in excinfo.value.message


def test_polite_client_does_not_retry_fatal_client_errors():
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get("https://source-a.test/data").mock(
            return_value=httpx.Response(404, json={"error": "missing"})
        )
        with pytest.raises(AdapterFetchError) as excinfo:
            _client().get_json()
    assert route.call_count == 1
    assert excinfo.value.code == "source_http_error"
    assert excinfo.value.attempts == 1
    assert "HTTP 404" in excinfo.value.message


def test_polite_client_rejects_oversized_responses():
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://source-a.test/data").mock(
            return_value=httpx.Response(200, json={"payload": "x" * 100})
        )
        with pytest.raises(AdapterFetchError) as excinfo:
            _client(max_response_bytes=10, max_retries=0).get_json()
    assert excinfo.value.code == "source_http_error"
    assert "too large" in excinfo.value.message


def test_polite_client_handles_timeouts_and_missing_endpoints():
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://source-a.test/data").mock(
            side_effect=httpx.ReadTimeout("too slow")
        )
        with pytest.raises(AdapterFetchError) as excinfo:
            _client(max_retries=0).get_json()
    assert excinfo.value.code == "source_request_failed"
    assert "timed out" in excinfo.value.message
    assert excinfo.value.attempts == 1

    with pytest.raises(AdapterFetchError) as excinfo:
        _client(endpoints=[]).get_json()
    assert excinfo.value.code == "source_not_configured"
    assert excinfo.value.attempts == 0


def test_polite_client_throttles_consecutive_requests():
    sleeps: list[float] = []
    clock = iter([0.0, 0.0, 0.2, 0.2])

    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://source-a.test/data").mock(
            side_effect=[
                httpx.Response(200, json={"n": 1}),
                httpx.Response(200, json={"n": 2}),
            ]
        )
        client = _client(
            endpoints=["https://source-a.test/data"],
            max_retries=0,
            min_interval_seconds=1.0,
            sleep=sleeps.append,
            monotonic=lambda: next(clock),
        )
        client.get_json()
        client.get_json()
    assert sleeps == [pytest.approx(0.8)]


# --- APR ----------------------------------------------------------------------


def _apr_payload() -> dict:
    return {
        "DatumPreseka": "2026-11-30",
        "Podaci": {
            "10000001": {
                "PoslovnoIme": "Test Softver DOO",
                "SifraOpstine": "07",
                "NazivOpstine": "Нови Сад",
                "NazivStatus": "Активан",
                "DatumOsnivanja": "2018-03-12",
                "NazivPravneForme": "Друштво са ограниченом одговорношћу",
                "SifraDelatnosti": "6201",
            },
            "10000002": {
                "PoslovnoIme": "Test Transport DOO",
                "SifraOpstine": "07",
                "NazivOpstine": "Novi Sad",
                "NazivStatus": "Aktivan",
                "DatumOsnivanja": "2015-06-01",
                "NazivPravneForme": "DOO",
                "SifraDelatnosti": "4941",
            },
            "10000003": {
                "PoslovnoIme": "Beograd Firma",
                "NazivOpstine": "Београд",
                "NazivStatus": "Активан",
                "SifraDelatnosti": "6201",
            },
            "10000004": {
                "PoslovnoIme": "Zatvorena Firma",
                "NazivOpstine": "Нови Сад",
                "NazivStatus": "Брисан",
                "SifraDelatnosti": "6201",
            },
            "10000005": {
                "PoslovnoIme": "Prodavnica",
                "NazivOpstine": "Нови Сад",
                "NazivStatus": "Активан",
                "SifraDelatnosti": "4711",
            },
            "10000006": "not-an-entry",
        },
    }


def test_apr_activity_classification_and_payload_filtering():
    assert classify_activity_code("6201", ("it",))[0] == "it"
    assert classify_activity_code("6201", ("logistics",)) == (None, None)
    assert classify_activity_code("4941", ("logistics",))[0] == "logistics"
    assert classify_activity_code("4941", ("it", "logistics"))[0] == "logistics"
    assert classify_activity_code("", ("it",)) == (None, None)

    result = parse_apr_payload(_apr_payload(), request=_request())
    assert len(result.records) == 2
    assert result.ignored_count == 4
    assert any("evaluated 6 register entries" in warning for warning in result.warnings)
    assert any("2026-11-30" in warning for warning in result.warnings)

    by_name = {record.name: record for record in result.records}
    software = by_name["Test Softver DOO"]
    assert software.category_hint == "it"
    assert "6201" in (software.category_hint_reason or "")
    assert software.registration_number == "10000001"
    assert software.source_record_id == "10000001"
    assert software.tax_number is None
    assert software.latitude is None
    assert software.location_accuracy == "unknown"
    assert "Registered with the Serbian Business Registers Agency" in (
        software.description or ""
    )
    assert "KD 2010 activity code: 6201" in (software.description or "")
    assert software.raw_data["snapshot_date"] == "2026-11-30"
    assert software.raw_data["maticni_broj"] == "10000001"
    assert software.raw_data["fields"]["NazivStatus"] == "Активан"
    assert software.extra_texts

    transport = by_name["Test Transport DOO"]
    assert transport.category_hint == "logistics"
    assert "4941" in (transport.category_hint_reason or "")

    it_only = parse_apr_payload(_apr_payload(), request=_request(("it",)))
    assert [record.name for record in it_only.records] == ["Test Softver DOO"]
    assert it_only.ignored_count == 5


def test_apr_payload_validation_and_adapter_availability():
    with pytest.raises(AdapterFetchError) as excinfo:
        parse_apr_payload([], request=_request())
    assert excinfo.value.code == "source_invalid_payload"

    with pytest.raises(AdapterFetchError) as excinfo:
        parse_apr_payload({"DatumPreseka": "2026-01-01"}, request=_request())
    assert excinfo.value.code == "source_invalid_payload"

    adapter = APRAdapter()
    enabled = Settings(apr_enabled=True, apr_endpoint="https://apr.example/data")
    disabled = Settings(apr_enabled=False, apr_endpoint="https://apr.example/data")
    missing_endpoint = Settings(apr_enabled=True, apr_endpoint="   ")
    assert adapter.is_available(enabled) is True
    assert adapter.is_available(disabled) is False
    assert "disabled" in (adapter.availability_note(disabled) or "")
    assert adapter.is_available(missing_endpoint) is False
    assert "APR_ENDPOINT" in (adapter.availability_note(missing_endpoint) or "")
    assert adapter.metadata(enabled).is_available is True
    assert adapter.metadata(disabled).is_available is False


# --- Fixture ------------------------------------------------------------------


def test_fixture_adapter_loads_only_synthetic_records_and_filters_categories():
    adapter = FixtureAdapter()
    settings = get_settings()
    assert adapter.is_available(settings) is True
    assert adapter.metadata(settings).is_available is True

    all_records = adapter.discover(_request(("it", "logistics")))
    assert len(all_records.records) == 3
    assert all(record.raw_data["fixture"] is True for record in all_records.records)
    assert any("synthetic" in warning.lower() for warning in all_records.warnings)
    assert all(
        (record.website or "").endswith(".example")
        for record in all_records.records
        if record.website
    )

    it_records = adapter.discover(_request(("it",)))
    assert [record.name for record in it_records.records] == [
        "Fixture Softver Studio DOO (synthetic)"
    ]
    assert it_records.ignored_count == 2

    logistics_records = adapter.discover(_request(("logistics",)))
    assert len(logistics_records.records) == 2
    assert logistics_records.ignored_count == 1

    disabled = Settings(enable_fixture_source=False)
    assert adapter.is_available(disabled) is False
    assert "disabled" in (adapter.availability_note(disabled) or "")


def test_fixture_validation_rejects_unmarked_files_and_bad_records():
    with pytest.raises(AdapterFetchError) as excinfo:
        load_fixture_records({"records": []}, request=_request())
    assert excinfo.value.code == "source_invalid_payload"

    with pytest.raises(AdapterFetchError) as excinfo:
        load_fixture_records({"fixture": True}, request=_request())
    assert excinfo.value.code == "source_invalid_payload"

    result = load_fixture_records(
        {
            "fixture": True,
            "records": [
                {"name": "  "},
                "not-an-object",
                {"name": "Synthetic IT", "tags": {"office": "it"}},
            ],
        },
        request=_request(("it",)),
    )
    assert len(result.records) == 1
    assert result.ignored_count == 2
    assert result.records[0].name == "Synthetic IT"


# --- Directory placeholder ----------------------------------------------------


def test_directory_adapter_is_transparently_unavailable():
    adapter = BusinessDirectoryAdapter()
    settings = get_settings()
    assert adapter.is_available(settings) is False
    assert "does not scrape" in (adapter.availability_note(settings) or "")
    metadata = adapter.metadata(settings)
    assert metadata.is_available is False
    assert metadata.availability_note
    with pytest.raises(AdapterUnavailableError) as excinfo:
        adapter.discover(_request())
    assert excinfo.value.code == "source_unavailable"


# --- Registry -----------------------------------------------------------------


def test_registry_catalog_matches_seeded_sources_and_availability():
    settings = get_settings()
    ids = [adapter.adapter_id for adapter in registry.adapters()]
    assert ids == ["openstreetmap", "apr", "public_directory", "fixture"]

    metadata = {item.adapter_id: item for item in registry.metadata(settings)}
    seeded_names = {source["name"] for source in BUILTIN_SOURCES}
    for adapter in registry.adapters():
        assert adapter.source_name in seeded_names
        assert registry.get_by_source_name(adapter.source_name) is adapter
        assert registry.id_for_source_name(adapter.source_name) == adapter.adapter_id

    assert metadata["openstreetmap"].is_available is True
    assert metadata["apr"].is_available is True
    assert metadata["fixture"].is_available is True
    assert metadata["public_directory"].is_available is False
    assert metadata["public_directory"].availability_note

    assert registry.get("missing") is None
    assert registry.get_by_source_name("missing") is None
    assert registry.id_for_source_name(None) is None


def test_registry_rejects_duplicate_ids_and_source_names():
    local = AdapterRegistry()
    adapter = OverpassAdapter()
    local.register(adapter)
    with pytest.raises(ValueError):
        local.register(OverpassAdapter())
    local.register(OverpassAdapter(), replace=True)

    conflicting = APRAdapter()
    conflicting.source_name = OverpassAdapter.source_name
    with pytest.raises(ValueError):
        local.register(conflicting)
    assert local.unregister("openstreetmap") is not None
    assert local.get("openstreetmap") is None

    fresh = build_default_registry()
    assert [item.adapter_id for item in fresh.adapters()] == [
        "openstreetmap",
        "apr",
        "public_directory",
        "fixture",
    ]
