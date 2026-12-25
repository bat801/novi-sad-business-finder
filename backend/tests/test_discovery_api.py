"""End-to-end API and engine tests for discovery runs.

Celery runs eagerly in tests, so a successful ``POST /api/discovery/runs``
executes the run before the response is returned. All external sources are
mocked with ``respx`` or synthetic fixture data; no test contacts the network.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import select

from app.db.session import SessionLocal
from app.discovery.base import AdapterResult, DiscoveredRecord, DiscoveryRequest
from app.discovery.engine import execute_run
from app.discovery.fixture import FIXTURE_SOURCE_NAME, FixtureAdapter
from app.discovery.registry import registry
from app.models import (
    Company,
    DiscoveryRun,
    DiscoveryRunStep,
    DuplicateCandidate,
)
from app.models.enums import DiscoveryRunStatus, RunStepStatus
from app.workers.tasks import execute_discovery_run

FIXTURE_SOURCE = "fixture"


def _run_payload(
    *,
    name: str = "Fixture discovery",
    sources: list[str] | None = None,
    categories: list[str] | None = None,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "run_name": name,
        "categories": categories if categories is not None else ["it", "logistics"],
        "selected_sources": sources if sources is not None else [FIXTURE_SOURCE],
        "options": options if options is not None else {},
    }


def _create_run(client, **overrides) -> dict[str, Any]:
    response = client.post("/api/discovery/runs", json=_run_payload(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


def _osm_payload(elements: list[dict[str, Any]]) -> dict[str, Any]:
    return {"elements": elements}


def _mock_overpass_json(payload: dict[str, Any]) -> None:
    for endpoint in (
        "https://overpass-a.test/api/interpreter",
        "https://overpass-b.test/api/interpreter",
    ):
        respx.post(endpoint).mock(return_value=httpx.Response(200, json=payload))


def _mock_overpass_failure() -> None:
    for endpoint in (
        "https://overpass-a.test/api/interpreter",
        "https://overpass-b.test/api/interpreter",
    ):
        respx.post(endpoint).mock(
            return_value=httpx.Response(
                502,
                text="<html><body>temporary maintenance</body></html>",
                headers={"content-type": "text/html"},
            )
        )


def _apr_payload() -> dict[str, Any]:
    return {
        "DatumPreseka": "2026-11-30",
        "Podaci": {
            "12345678": {
                "PoslovnoIme": "APR Test Softver DOO",
                "SifraOpstine": "07",
                "NazivOpstine": "Нови Сад",
                "NazivStatus": "Активан",
                "DatumOsnivanja": "2019-01-15",
                "NazivPravneForme": "DOO",
                "SifraDelatnosti": "6201",
            },
            "87654321": {
                "PoslovnoIme": "APR Test Transport DOO",
                "SifraOpstine": "07",
                "NazivOpstine": "Нови Сад",
                "NazivStatus": "Активан",
                "DatumOsnivanja": "2017-04-20",
                "NazivPravneForme": "DOO",
                "SifraDelatnosti": "4941",
            },
        },
    }


def _mock_apr(payload: dict[str, Any] | None = None) -> None:
    respx.get("https://apr.test/api/opendata/companies").mock(
        return_value=httpx.Response(200, json=payload or _apr_payload())
    )


def _company_ids() -> list[int]:
    with SessionLocal() as session:
        return list(session.scalars(select(Company.id).order_by(Company.id)).all())


def _manual_run(
    *,
    status: str = DiscoveryRunStatus.PENDING.value,
    cancel_requested: bool = False,
    source_name: str = FIXTURE_SOURCE_NAME,
    options: dict[str, Any] | None = None,
) -> int:
    with SessionLocal() as session:
        run = DiscoveryRun(
            run_name="Manual test run",
            target_city="Novi Sad",
            selected_categories=["it", "logistics"],
            selected_sources=["fixture"],
            options=options or {"geographic_scope": "city"},
            status=status,
            cancel_requested=cancel_requested,
            progress={
                "stage": "queued",
                "total_sources": 1,
                "completed_sources": 0,
                "failed_sources": 0,
                "processed_sources": 0,
                "processed_records": 0,
                "current_source": None,
                "warnings": [],
                "errors": [],
                "message": "Manual test run",
            },
        )
        session.add(run)
        session.flush()
        session.add(
            DiscoveryRunStep(
                run_id=run.id,
                source_name=source_name,
                status=RunStepStatus.PENDING.value,
            )
        )
        session.commit()
        return run.id


# --- Catalog and fixture happy path ------------------------------------------


def test_discovery_source_catalog_exposes_availability_and_limitations(client):
    response = client.get("/api/discovery/sources")
    assert response.status_code == 200
    items = response.json()
    assert len(items) == 4
    by_id = {item["adapter_id"]: item for item in items}
    assert set(by_id) == {"openstreetmap", "apr", "public_directory", "fixture"}
    assert by_id["openstreetmap"]["source_name"] == "OpenStreetMap"
    assert by_id["apr"]["source_name"] == "APR - Serbian Business Registers Agency"
    assert by_id["public_directory"]["is_available"] is False
    assert by_id["public_directory"]["availability_note"]
    assert by_id["fixture"]["is_available"] is True
    for item in items:
        assert item["description"]
        assert item["what_collected"]
        assert item["limitations"]
        assert item["access_requirements"]
        assert item["rate_limits"]


def test_fixture_run_creates_companies_contacts_history_and_is_idempotent(client):
    first = _create_run(client)
    assert first["status"] == "completed"
    assert first["discovered_count"] == 3
    assert first["new_company_count"] == 3
    assert first["updated_company_count"] == 0
    assert first["duplicate_count"] == 0
    assert first["failed_count"] == 0
    assert first["ignored_count"] == 0
    assert first["can_retry"] is False
    assert first["can_cancel"] is False
    assert first["started_at"] is not None
    assert first["completed_at"] is not None
    assert first["created_at"] and first["updated_at"]
    assert first["progress"]["processed_records"] == 3
    assert first["progress"]["completed_sources"] == 1
    assert first["progress"]["failed_sources"] == 0
    assert any("synthetic" in warning.lower() for warning in first["progress"]["warnings"])

    assert len(first["steps"]) == 1
    step = first["steps"][0]
    assert step["adapter_id"] == "fixture"
    assert step["source_name"] == FIXTURE_SOURCE_NAME
    assert step["display_name"]
    assert step["status"] == "completed"
    assert step["attempts"] == 1
    assert step["discovered_count"] == 3
    assert step["new_count"] == 3
    assert step["updated_count"] == 0
    assert step["failed_count"] == 0

    assert len(first["companies"]) == 3
    assert all(item["is_new"] is True for item in first["companies"])
    assert all(item["enrichment_status"] == "source_ingested" for item in first["companies"])
    assert all(item["linked_at"] for item in first["companies"])
    by_name = {item["name"]: item for item in first["companies"]}
    assert by_name["Fixture Softver Studio DOO (synthetic)"]["category"] == "it"
    assert by_name["Fixture Logistika Transport DOO (synthetic)"]["category"] == "logistics"
    assert by_name["Fixture Kargo Servis DOO (synthetic)"]["category"] == "logistics"
    assert all(item["data_quality_score"] > 0 for item in first["companies"])

    company_id = by_name["Fixture Softver Studio DOO (synthetic)"]["company_id"]
    detail = client.get(f"/api/companies/{company_id}")
    assert detail.status_code == 200
    company = detail.json()
    assert company["discovery_status"] == "discovered"
    assert company["verification_status"] == "discovered"
    assert company["manual_fields"] == []
    assert company["location_source"] == "discovery:fixture"
    assert company["website"] == "https://fixture-softver.example"
    assert company["registration_number"] == "99000001"
    assert company["primary_email"] == "office@fixture-softver.example"
    assert company["primary_phone"] == "+381210001001"
    contacts = {item["contact_type"]: item for item in company["contacts"]}
    assert contacts["email"]["verification_status"] == "discovered"
    assert contacts["email"]["source_name"] == FIXTURE_SOURCE_NAME
    assert contacts["phone"]["value"] == "+381210001001"
    assert company["sources"][0]["source_name"] == FIXTURE_SOURCE_NAME
    assert company["sources"][0]["source_record_id"] == "fixture-it-001"
    assert company["sources"][0]["source_url"] == "https://fixture-softver.example"
    assert any(
        item["field_name"] == "created" and item["verification_source"] == FIXTURE_SOURCE_NAME
        for item in company["verification_history"]
    )

    second = _create_run(client, name="Fixture discovery repeat")
    assert second["status"] == "completed"
    assert second["discovered_count"] == 3
    assert second["new_company_count"] == 0
    assert second["updated_company_count"] == 3
    assert second["duplicate_count"] == 0
    assert second["companies"][0]["is_new"] is False
    assert {item["company_id"] for item in second["companies"]} == {
        item["company_id"] for item in first["companies"]
    }
    assert len(_company_ids()) == 3


def test_repeat_discovery_refreshes_changed_source_record(client, monkeypatch, tmp_path):
    from pathlib import Path
    import json

    from app.core.config import get_settings

    fixture_path = (
        Path(__file__).resolve().parent.parent / "fixtures" / "discovery_fixture.json"
    )
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    changed_path = tmp_path / "changed_fixture.json"
    changed_path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(
        get_settings(), "fixture_source_file", str(changed_path)
    )

    first = _create_run(client, name="Fixture discovery before change")
    assert first["new_company_count"] == 3
    original_ids = {item["company_id"] for item in first["companies"]}

    updated_record = payload["records"][0]
    updated_record["description"] = "Updated synthetic description from repeat discovery."
    updated_record["address"] = "Updated Fixture Street 10, Novi Sad"
    updated_record["website"] = "https://fixture-softver-updated.example"
    updated_record["latitude"] = 45.256
    updated_record["longitude"] = 19.846
    updated_record["emails"] = [
        "office@fixture-softver.example",
        "new-contact@fixture-softver.example",
    ]
    changed_path.write_text(json.dumps(payload), encoding="utf-8")

    second = _create_run(client, name="Fixture discovery after change")
    assert second["status"] == "completed"
    assert second["discovered_count"] == 3
    assert second["new_company_count"] == 0
    assert second["updated_company_count"] == 3
    assert {item["company_id"] for item in second["companies"]} == original_ids
    assert len(_company_ids()) == 3

    target_item = next(
        item
        for item in second["companies"]
        if item["name"] == "Fixture Softver Studio DOO (synthetic)"
    )
    company = client.get(f"/api/companies/{target_item['company_id']}").json()
    assert company["description"] == updated_record["description"]
    assert company["address"] == "Updated Fixture Street 10, Novi Sad"
    assert company["website"] == "https://fixture-softver-updated.example"
    assert company["latitude"] == pytest.approx(45.256)
    assert company["longitude"] == pytest.approx(19.846)
    assert company["location_source"] == "discovery:fixture"
    emails = {
        contact["normalized_value"]
        for contact in company["contacts"]
        if contact["contact_type"] == "email"
    }
    assert {
        "office@fixture-softver.example",
        "new-contact@fixture-softver.example",
    } <= emails
    history_fields = {entry["field_name"] for entry in company["verification_history"]}
    assert {"description", "address", "website", "location"} <= history_fields


# --- Multiple sources, OSM and APR ------------------------------------------


def test_fixture_and_osm_auto_merge_by_website_domain(client):
    osm_payload = _osm_payload(
        [
            {
                "type": "node",
                "id": 9001,
                "lat": 45.2551,
                "lon": 19.8452,
                "tags": {
                    "name": "Fixture Softver Studio DOO",
                    "office": "it",
                    "website": "https://fixture-softver.example",
                    "email": "osm@fixture-softver.example",
                    "addr:street": "Fixture Street",
                    "addr:housenumber": "1",
                },
            }
        ]
    )
    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://overpass-a.test/api/interpreter").mock(
            return_value=httpx.Response(200, json=osm_payload)
        )
        mock.post("https://overpass-b.test/api/interpreter").mock(
            return_value=httpx.Response(200, json=osm_payload)
        )
        run = _create_run(
            client,
            name="Fixture plus OSM",
            sources=["fixture", "openstreetmap"],
        )

    assert run["status"] == "completed"
    assert run["discovered_count"] == 4
    assert run["new_company_count"] == 3
    assert run["updated_company_count"] == 1
    assert run["duplicate_count"] == 0
    assert {item["adapter_id"] for item in run["steps"]} == {"fixture", "openstreetmap"}
    assert len(run["companies"]) == 3
    assert len(_company_ids()) == 3

    fixture_company = next(
        item
        for item in run["companies"]
        if item["name"] == "Fixture Softver Studio DOO (synthetic)"
    )
    assert fixture_company["is_new"] is True
    company = client.get(f"/api/companies/{fixture_company['company_id']}").json()
    assert company["source_count"] == 2
    assert {item["source_name"] for item in company["sources"]} == {
        FIXTURE_SOURCE_NAME,
        "OpenStreetMap",
    }
    emails = {
        item["normalized_value"]
        for item in company["contacts"]
        if item["contact_type"] == "email"
    }
    assert "office@fixture-softver.example" in emails
    assert "osm@fixture-softver.example" in emails
    # The canonical fixture record keeps its original website and address.
    assert company["website"] == "https://fixture-softver.example"
    assert company["address"] == "Fixture Street 1, Novi Sad"


def test_osm_only_run_creates_it_company_with_normalized_contacts(client):
    osm_payload = _osm_payload(
        [
            {
                "type": "node",
                "id": 9100,
                "lat": 45.2551,
                "lon": 19.8452,
                "tags": {
                    "name": "OSM Only Softver",
                    "office": "software",
                    "website": "https://osm-only.example",
                    "email": "Office@OSM-Only.example",
                    "phone": "+381 21 123 456",
                    "addr:street": "Bulevar Oslobođenja",
                    "addr:housenumber": "7",
                    "addr:city": "Novi Sad",
                },
            }
        ]
    )
    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://overpass-a.test/api/interpreter").mock(
            return_value=httpx.Response(200, json=osm_payload)
        )
        mock.post("https://overpass-b.test/api/interpreter").mock(
            return_value=httpx.Response(200, json=osm_payload)
        )
        run = _create_run(client, name="OSM only", sources=["openstreetmap"])

    assert run["status"] == "completed"
    assert run["discovered_count"] == 1
    assert run["new_company_count"] == 1
    company = run["companies"][0]
    assert company["name"] == "OSM Only Softver"
    assert company["category"] == "it"
    detail = client.get(f"/api/companies/{company['company_id']}").json()
    assert detail["source_count"] == 1
    assert detail["sources"][0]["source_name"] == "OpenStreetMap"
    assert detail["sources"][0]["source_record_id"] == "node/9100"
    assert detail["sources"][0]["source_url"] == "https://www.openstreetmap.org/node/9100"
    contacts = {item["contact_type"]: item for item in detail["contacts"]}
    assert contacts["email"]["value"] == "office@osm-only.example"
    assert contacts["phone"]["value"] == "+38121123456"
    assert detail["address"] == "Bulevar Oslobođenja 7, Novi Sad"
    assert detail["location_accuracy"] == "building"
    assert detail["location_source"] == "discovery:openstreetmap"


def test_apr_only_run_creates_registry_companies_with_category_hints(client):
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://apr.test/api/opendata/companies").mock(
            return_value=httpx.Response(200, json=_apr_payload())
        )
        run = _create_run(client, name="APR only", sources=["apr"])

    assert run["status"] == "completed"
    assert run["discovered_count"] == 2
    assert run["new_company_count"] == 2
    assert len(run["companies"]) == 2
    by_name = {item["name"]: item for item in run["companies"]}
    assert by_name["APR Test Softver DOO"]["category"] == "it"
    assert by_name["APR Test Transport DOO"]["category"] == "logistics"
    company = client.get(
        f"/api/companies/{by_name['APR Test Softver DOO']['company_id']}"
    ).json()
    assert company["registration_number"] == "12345678"
    assert company["category"] == "it"
    assert company["classification_source"] == "apr"
    assert company["contacts"] == []
    assert company["sources"][0]["source_name"] == "APR - Serbian Business Registers Agency"
    assert company["sources"][0]["source_record_id"] == "12345678"


def test_weak_duplicate_is_flagged_for_review_without_merging(client):
    first = _create_run(client)
    assert len(first["companies"]) == 3

    osm_payload = _osm_payload(
        [
            {
                "type": "node",
                "id": 9200,
                "lat": 44.8,
                "lon": 19.2,
                "tags": {
                    "name": "Fixture Softver Studio DOO (synthetic)",
                    "office": "it",
                },
            }
        ]
    )
    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://overpass-a.test/api/interpreter").mock(
            return_value=httpx.Response(200, json=osm_payload)
        )
        mock.post("https://overpass-b.test/api/interpreter").mock(
            return_value=httpx.Response(200, json=osm_payload)
        )
        run = _create_run(client, name="Weak duplicate", sources=["openstreetmap"])

    assert run["status"] == "completed"
    assert run["discovered_count"] == 1
    assert run["new_company_count"] == 1
    assert run["duplicate_count"] == 1
    assert len(_company_ids()) == 4
    duplicate = run["companies"][0]
    assert duplicate["needs_review"] is True
    with SessionLocal() as session:
        company = session.get(Company, duplicate["company_id"])
        assert company is not None
        assert company.needs_review is True
        assert "Possible duplicate" in (company.review_reason or "")
        candidates = list(
            session.scalars(
                select(DuplicateCandidate).where(
                    (
                        (DuplicateCandidate.company_id == company.id)
                        | (DuplicateCandidate.candidate_company_id == company.id)
                    ),
                    DuplicateCandidate.status == "pending",
                )
            ).all()
        )
        assert candidates
        assert {
            candidates[0].company_id,
            candidates[0].candidate_company_id,
        } & {item["company_id"] for item in first["companies"]}


# --- Failure isolation, retry, cancellation ---------------------------------


def test_source_failure_is_isolated_and_retry_only_reruns_failed_source(client):
    with respx.mock(assert_all_called=False) as mock:
        # First run: three OSM attempts fail (a, b, a). Retry: a succeeds.
        mock.post("https://overpass-a.test/api/interpreter").mock(
            side_effect=[
                httpx.Response(502, text="<html>bad</html>", headers={"content-type": "text/html"}),
                httpx.Response(502, text="<html>bad</html>", headers={"content-type": "text/html"}),
                httpx.Response(
                    200,
                    json=_osm_payload(
                        [
                            {
                                "type": "node",
                                "id": 9300,
                                "lat": 45.25,
                                "lon": 19.84,
                                "tags": {"name": "Retry IT", "office": "it"},
                            }
                        ]
                    ),
                ),
            ]
        )
        mock.post("https://overpass-b.test/api/interpreter").mock(
            side_effect=[
                httpx.Response(502, text="<html>bad</html>", headers={"content-type": "text/html"}),
                httpx.Response(502, text="<html>bad</html>", headers={"content-type": "text/html"}),
            ]
        )

        first = _create_run(
            client,
            name="Partial source failure",
            sources=["fixture", "openstreetmap"],
        )
        assert first["status"] == "completed_with_errors"
        assert first["new_company_count"] == 3
        assert first["failed_count"] == 0
        assert first["can_retry"] is True
        failed_step = next(item for item in first["steps"] if item["adapter_id"] == "openstreetmap")
        assert failed_step["status"] == "failed"
        assert failed_step["attempts"] == 1
        assert "HTTP 502" in (failed_step["error_message"] or "")
        assert "<html>" not in (failed_step["error_message"] or "")
        assert "Traceback" not in (failed_step["error_message"] or "")
        assert "OpenStreetMap" in (first["error_summary"] or "")

        retried = client.post(f"/api/discovery/runs/{first['id']}/retry")
        assert retried.status_code == 202, retried.text
        data = retried.json()
    assert data["status"] == "completed"
    assert data["new_company_count"] == 4
    fixture_step = next(item for item in data["steps"] if item["adapter_id"] == "fixture")
    osm_step = next(item for item in data["steps"] if item["adapter_id"] == "openstreetmap")
    assert fixture_step["status"] == "completed"
    assert fixture_step["attempts"] == 1
    assert osm_step["status"] == "completed"
    assert osm_step["attempts"] == 2
    assert data["error_summary"] is None


def test_all_sources_failing_marks_run_failed_and_retry_can_complete(client):
    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://overpass-a.test/api/interpreter").mock(
            side_effect=[
                httpx.Response(502, text="<html>bad</html>", headers={"content-type": "text/html"}),
                httpx.Response(502, text="<html>bad</html>", headers={"content-type": "text/html"}),
                httpx.Response(502, text="<html>bad</html>", headers={"content-type": "text/html"}),
                httpx.Response(200, json=_osm_payload([])),
            ]
        )
        mock.post("https://overpass-b.test/api/interpreter").mock(
            side_effect=[
                httpx.Response(502, text="<html>bad</html>", headers={"content-type": "text/html"}),
                httpx.Response(502, text="<html>bad</html>", headers={"content-type": "text/html"}),
            ]
        )
        mock.get("https://apr.test/api/opendata/companies").mock(
            side_effect=[
                httpx.Response(502, text="<html>bad</html>", headers={"content-type": "text/html"}),
                httpx.Response(502, text="<html>bad</html>", headers={"content-type": "text/html"}),
                httpx.Response(502, text="<html>bad</html>", headers={"content-type": "text/html"}),
                httpx.Response(200, json=_apr_payload()),
            ]
        )
        first = _create_run(
            client,
            name="All sources fail",
            sources=["openstreetmap", "apr"],
        )
        assert first["status"] == "failed"
        assert first["can_retry"] is True
        assert all(step["status"] == "failed" for step in first["steps"])
        assert all("<html>" not in (step["error_message"] or "") for step in first["steps"])

        retried = client.post(f"/api/discovery/runs/{first['id']}/retry")
        assert retried.status_code == 202, retried.text
        data = retried.json()
    assert data["status"] == "completed"
    assert data["discovered_count"] == 2
    assert all(step["attempts"] == 2 for step in data["steps"])


def test_pending_run_cancel_skips_steps_and_running_cancel_is_idempotent(client):
    pending_id = _manual_run()
    cancelled = client.post(f"/api/discovery/runs/{pending_id}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    pending = cancelled.json()
    assert pending["status"] == "cancelled"
    assert pending["cancel_requested"] is True
    assert pending["can_cancel"] is False
    assert pending["steps"][0]["status"] == "skipped"
    assert pending["progress"]["stage"] == "cancelled"

    running_id = _manual_run(status=DiscoveryRunStatus.RUNNING.value)
    first = client.post(f"/api/discovery/runs/{running_id}/cancel")
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "running"
    assert first.json()["cancel_requested"] is True
    assert first.json()["can_cancel"] is False
    second = client.post(f"/api/discovery/runs/{running_id}/cancel")
    assert second.status_code == 200
    assert second.json()["cancel_requested"] is True


def test_execute_run_with_preset_cancel_request_does_not_ingest_records():
    run_id = _manual_run(cancel_requested=True)
    result = execute_run(run_id)
    assert result.status == "cancelled"
    with SessionLocal() as session:
        run = session.get(DiscoveryRun, run_id)
        assert run is not None
        assert run.status == "cancelled"
        assert run.progress["stage"] == "cancelled"
        steps = list(
            session.scalars(
                select(DiscoveryRunStep).where(DiscoveryRunStep.run_id == run_id)
            ).all()
        )
        assert steps[0].status == "skipped"
    assert _company_ids() == []


def test_mid_run_cancel_is_cooperative_and_skips_unfinished_step():
    original = registry.get("fixture")
    assert original is not None

    class CancellingFixtureAdapter(FixtureAdapter):
        def discover(self, request: DiscoveryRequest) -> AdapterResult:
            with SessionLocal() as session:
                run = session.get(DiscoveryRun, run_id)
                assert run is not None
                run.cancel_requested = True
                session.commit()
            return AdapterResult(
                records=[
                    DiscoveredRecord(
                        name="Synthetic cancellation record",
                        category_hint="it",
                        source_record_id="cancel-1",
                        city="Novi Sad",
                    )
                ]
            )

    run_id = _manual_run()
    fake = CancellingFixtureAdapter()
    registry.register(fake, replace=True)
    try:
        result = execute_run(run_id)
    finally:
        registry.register(original, replace=True)

    assert result.status == "cancelled"
    with SessionLocal() as session:
        run = session.get(DiscoveryRun, run_id)
        assert run is not None
        assert run.status == "cancelled"
        steps = list(
            session.scalars(
                select(DiscoveryRunStep).where(DiscoveryRunStep.run_id == run_id)
            ).all()
        )
        assert steps[0].status == "skipped"
    assert _company_ids() == []


# --- Validation, pagination and conflict handling ---------------------------


def test_create_run_validation_errors(client):
    bad_payloads = [
        (_run_payload(name="   "), "run_name"),
        (_run_payload(categories=[]), "categories"),
        (_run_payload(categories=["retail"]), "categories"),
        (_run_payload(sources=[]), "selected_sources"),
        (_run_payload(sources=["does-not-exist"]), "does-not-exist"),
        (_run_payload(sources=["public_directory"]), "not available"),
        (_run_payload(options={"geographic_scope": "planet"}), "geographic_scope"),
        (_run_payload(options={"max_records_per_source": 0}), "max_records_per_source"),
        (_run_payload(options={"unknown_option": True}), "unknown_option"),
    ]
    for payload, fragment in bad_payloads:
        response = client.post("/api/discovery/runs", json=payload)
        assert response.status_code == 422, (payload, response.text)
        error = response.json()["error"]
        assert error["code"] == "validation_error"
        assert fragment.lower() in (error["message"] + str(error.get("details", ""))).lower()

    wrong_city = client.post(
        "/api/discovery/runs",
        json={**_run_payload(), "target_city": "Beograd"},
    )
    assert wrong_city.status_code == 422
    assert "Novi Sad" in wrong_city.json()["error"]["message"]

    assert _company_ids() == []


def test_run_list_filter_pagination_and_not_found(client):
    first = _create_run(client, name="First fixture run")
    second = _create_run(client, name="Second fixture run")

    listing = client.get("/api/discovery/runs?page_size=1&page=1")
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 2
    assert body["page"] == 1
    assert body["page_size"] == 1
    assert body["pages"] == 2
    assert body["items"][0]["id"] == second["id"]

    second_page = client.get("/api/discovery/runs?page_size=1&page=2").json()
    assert second_page["items"][0]["id"] == first["id"]

    completed = client.get("/api/discovery/runs?status=completed").json()
    assert completed["total"] == 2
    failed = client.get("/api/discovery/runs?status=failed").json()
    assert failed["total"] == 0

    bad_status = client.get("/api/discovery/runs?status=bogus")
    assert bad_status.status_code == 422
    assert bad_status.json()["error"]["code"] == "validation_error"

    for method, path in [
        ("get", "/api/discovery/runs/999999"),
        ("post", "/api/discovery/runs/999999/retry"),
        ("post", "/api/discovery/runs/999999/cancel"),
    ]:
        response = getattr(client, method)(path)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


def test_retry_and_cancel_conflicts(client):
    completed = _create_run(client)
    retry = client.post(f"/api/discovery/runs/{completed['id']}/retry")
    assert retry.status_code == 409
    assert retry.json()["error"]["code"] == "conflict"

    cancel = client.post(f"/api/discovery/runs/{completed['id']}/cancel")
    assert cancel.status_code == 409
    assert cancel.json()["error"]["code"] == "conflict"

    with SessionLocal() as session:
        run = DiscoveryRun(
            run_name="No failed steps",
            target_city="Novi Sad",
            selected_categories=["it"],
            selected_sources=["fixture"],
            options={"geographic_scope": "city"},
            status=DiscoveryRunStatus.COMPLETED_WITH_ERRORS.value,
            progress={},
        )
        session.add(run)
        session.flush()
        session.add(
            DiscoveryRunStep(
                run_id=run.id,
                source_name=FIXTURE_SOURCE_NAME,
                status=RunStepStatus.COMPLETED.value,
            )
        )
        session.commit()
        run_id = run.id

    no_failed = client.post(f"/api/discovery/runs/{run_id}/retry")
    assert no_failed.status_code == 409
    assert "no failed sources" in no_failed.json()["error"]["message"].lower()


def test_max_records_per_source_truncates_and_warns(client):
    run = _create_run(
        client,
        name="Limited fixture run",
        options={"max_records_per_source": 2},
    )
    assert run["status"] == "completed"
    assert run["discovered_count"] == 2
    assert run["new_company_count"] == 2
    assert len(run["companies"]) == 2
    assert any(
        "truncated" in warning.lower() for warning in run["progress"]["warnings"]
    )


def test_queue_dispatch_failure_marks_run_failed_and_returns_503(client, monkeypatch):
    def _raise_queue(*args, **kwargs):
        raise RuntimeError("redis unavailable")

    monkeypatch.setattr(execute_discovery_run, "delay", _raise_queue)
    response = client.post("/api/discovery/runs", json=_run_payload(name="Queue failure"))
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "queue_unavailable"
    run_id = error["details"]["run_id"]

    with SessionLocal() as session:
        run = session.get(DiscoveryRun, run_id)
        assert run is not None
        assert run.status == "failed"
        assert "could not be queued" in (run.error_summary or "").lower()
        steps = list(
            session.scalars(
                select(DiscoveryRunStep).where(DiscoveryRunStep.run_id == run_id)
            ).all()
        )
        assert steps[0].status == "skipped"
    assert _company_ids() == []
