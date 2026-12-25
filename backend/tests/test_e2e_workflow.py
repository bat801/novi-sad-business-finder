"""API-level end-to-end test for the main lead-generation workflow.

Runs entirely against the synthetic fixture discovery source (no live network
requests): discovery run -> company directory -> search/filters -> company
details -> dashboard analytics -> CSV export.
"""

from __future__ import annotations

import csv
import io

import pytest

from app.discovery.fixture import FIXTURE_SOURCE_NAME
from app.services.export import EXPORT_COLUMNS

FIXTURE_SOURCE = "fixture"
KARGO = "Fixture Kargo Servis DOO (synthetic)"
LOGISTIKA = "Fixture Logistika Transport DOO (synthetic)"
SOFTVER = "Fixture Softver Studio DOO (synthetic)"
EXPECTED_NAMES = [KARGO, LOGISTIKA, SOFTVER]


def _parse_csv(content: bytes) -> tuple[list[str], list[dict[str, str]]]:
    assert content.startswith(b"\xef\xbb\xbf"), "CSV must start with a UTF-8 BOM"
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    rows = list(reader)
    return list(reader.fieldnames or []), rows


def _directory_names(client, params: dict[str, object] | None = None) -> list[str]:
    query: dict[str, object] = {"sort_by": "name", "sort_order": "asc"}
    if params:
        query.update(params)
    response = client.get("/api/companies", params=query)
    assert response.status_code == 200, response.text
    return [item["name"] for item in response.json()["items"]]


def test_main_workflow_discovery_to_directory_details_dashboard_and_export(client):
    # 1. Workspace starts empty ------------------------------------------------
    empty_directory = client.get("/api/companies")
    assert empty_directory.status_code == 200
    assert empty_directory.json()["total"] == 0
    empty_summary = client.get("/api/dashboard/summary")
    assert empty_summary.status_code == 200
    assert empty_summary.json()["total_companies"] == 0

    # 2. Discovery run populates synthetic companies ---------------------------
    run_response = client.post(
        "/api/discovery/runs",
        json={
            "run_name": "E2E fixture workflow",
            "categories": ["it", "logistics"],
            "selected_sources": [FIXTURE_SOURCE],
            "options": {"geographic_scope": "city", "enrich_websites": False},
        },
    )
    assert run_response.status_code == 201, run_response.text
    assert run_response.headers.get("x-request-id")
    run = run_response.json()
    assert run["status"] == "completed"
    assert run["discovered_count"] == 3
    assert run["new_company_count"] == 3
    assert run["updated_company_count"] == 0
    assert run["duplicate_count"] == 0
    assert run["failed_count"] == 0
    assert run["ignored_count"] == 0
    assert run["error_summary"] is None
    assert len(run["steps"]) == 1
    step = run["steps"][0]
    assert step["adapter_id"] == FIXTURE_SOURCE
    assert step["source_name"] == FIXTURE_SOURCE_NAME
    assert step["status"] == "completed"
    assert step["attempts"] == 1
    assert any("synthetic" in warning.lower() for warning in run["progress"]["warnings"])
    assert len(run["companies"]) == 3
    company_ids_by_name = {item["name"]: item["company_id"] for item in run["companies"]}
    assert sorted(company_ids_by_name) == EXPECTED_NAMES

    # 3. Directory listing, search and filters ---------------------------------
    directory_response = client.get(
        "/api/companies", params={"sort_by": "name", "sort_order": "asc"}
    )
    assert directory_response.status_code == 200
    directory = directory_response.json()
    assert directory["total"] == 3
    assert directory["pages"] == 1
    assert [item["name"] for item in directory["items"]] == EXPECTED_NAMES
    items_by_name = {item["name"]: item for item in directory["items"]}
    assert items_by_name[SOFTVER]["category"] == "it"
    assert items_by_name[LOGISTIKA]["category"] == "logistics"
    assert items_by_name[KARGO]["category"] == "logistics"
    assert items_by_name[SOFTVER]["has_email"] is True
    assert items_by_name[LOGISTIKA]["has_email"] is True
    assert items_by_name[KARGO]["has_email"] is False
    assert all(item["has_phone"] for item in directory["items"])
    assert all(item["has_website"] for item in directory["items"])
    assert all(item["city"] == "Novi Sad" for item in directory["items"])
    assert all(item["latitude"] is not None and item["longitude"] is not None for item in directory["items"])
    assert all(item["verification_status"] == "discovered" for item in directory["items"])

    assert _directory_names(client, {"category": "it"}) == [SOFTVER]
    assert _directory_names(client, {"category": "logistics"}) == [KARGO, LOGISTIKA]
    assert _directory_names(client, {"q": "softver"}) == [SOFTVER]
    assert _directory_names(client, {"q": "logistika"}) == [LOGISTIKA]
    assert _directory_names(client, {"has_email": "true"}) == [LOGISTIKA, SOFTVER]
    assert _directory_names(client, {"has_email": "false"}) == [KARGO]
    assert _directory_names(client, {"has_phone": "true"}) == EXPECTED_NAMES
    assert _directory_names(client, {"has_website": "true"}) == EXPECTED_NAMES
    assert _directory_names(client, {"has_location": "true"}) == EXPECTED_NAMES

    sources_response = client.get("/api/sources")
    assert sources_response.status_code == 200
    fixture_source = next(
        source for source in sources_response.json() if source["name"] == FIXTURE_SOURCE_NAME
    )
    assert _directory_names(client, {"source_id": fixture_source["id"]}) == EXPECTED_NAMES

    # 4. Company details keep contact/source attribution -----------------------
    softver_id = company_ids_by_name[SOFTVER]
    detail_response = client.get(f"/api/companies/{softver_id}")
    assert detail_response.status_code == 200
    detail = detail_response.json()
    assert detail["name"] == SOFTVER
    assert detail["category"] == "it"
    assert detail["category_label"] == "IT"
    assert detail["city"] == "Novi Sad"
    assert detail["address"] == "Fixture Street 1, Novi Sad"
    assert detail["website"] == "https://fixture-softver.example"
    assert detail["website_domain"] == "fixture-softver.example"
    assert detail["registration_number"] == "99000001"
    assert detail["tax_number"] == "990000001"
    assert detail["latitude"] == pytest.approx(45.2551)
    assert detail["longitude"] == pytest.approx(19.8452)
    assert detail["discovery_status"] == "discovered"
    assert detail["verification_status"] == "discovered"
    assert detail["location_source"] == f"discovery:{FIXTURE_SOURCE}"
    assert detail["primary_email"] == "office@fixture-softver.example"
    assert detail["primary_phone"] == "+381210001001"

    contacts = {contact["contact_type"]: contact for contact in detail["contacts"]}
    assert contacts["email"]["value"] == "office@fixture-softver.example"
    assert contacts["email"]["verification_status"] == "discovered"
    assert contacts["email"]["source_name"] == FIXTURE_SOURCE_NAME
    assert contacts["phone"]["value"] == "+381210001001"
    assert contacts["phone"]["verification_status"] == "discovered"
    assert contacts["phone"]["source_name"] == FIXTURE_SOURCE_NAME

    assert len(detail["sources"]) == 1
    source_link = detail["sources"][0]
    assert source_link["source_name"] == FIXTURE_SOURCE_NAME
    assert source_link["source_record_id"] == "fixture-it-001"
    assert source_link["source_url"] == "https://fixture-softver.example"
    assert any(
        event["field_name"] == "created"
        and event["verification_source"] == FIXTURE_SOURCE_NAME
        for event in detail["verification_history"]
    )

    kargo_detail = client.get(f"/api/companies/{company_ids_by_name[KARGO]}").json()
    kargo_contacts = {contact["contact_type"]: contact for contact in kargo_detail["contacts"]}
    assert "email" not in kargo_contacts
    assert kargo_contacts["facebook"]["value"] == "https://fixture-kargo.example/facebook"
    assert kargo_contacts["facebook"]["source_name"] == FIXTURE_SOURCE_NAME

    # 5. Dashboard analytics reflect the discovered records --------------------
    summary_response = client.get("/api/dashboard/summary")
    assert summary_response.status_code == 200
    summary = summary_response.json()
    assert summary["total_companies"] == 3
    assert summary["it_companies"] == 1
    assert summary["logistics_companies"] == 2
    assert summary["companies_with_email"] == 2
    assert summary["companies_with_phone"] == 3
    assert summary["companies_with_website"] == 3
    assert summary["mapped_companies"] == 3
    assert summary["verified_companies"] == 0
    assert summary["needs_review_companies"] == 0
    assert summary["pending_duplicates"] == 0
    assert summary["active_discovery_runs"] == 0
    assert {item["id"] for item in summary["recent_companies"]} == set(
        company_ids_by_name.values()
    )
    assert {
        item["category"]: item["count"] for item in summary["companies_by_category"]
    } == {"it": 1, "logistics": 2, "other": 0, "uncertain": 0}
    completeness = {
        item["key"]: item["count"] for item in summary["contact_completeness"]
    }
    assert completeness == {
        "email": 2,
        "phone": 3,
        "website": 3,
        "address": 3,
        "location": 3,
        "any_contact": 3,
        "email_and_phone": 2,
    }

    history_response = client.get("/api/dashboard/discovery-history")
    assert history_response.status_code == 200
    history = history_response.json()
    assert history["window_days"] == 30
    assert history["totals"]["runs"] == 1
    assert history["totals"]["completed"] == 1
    assert history["totals"]["failed"] == 0
    assert history["totals"]["active"] == 0
    assert history["totals"]["discovered"] == 3
    assert history["totals"]["new_companies"] == 3
    assert history["totals"]["updated_companies"] == 0
    assert len(history["recent_runs"]) == 1
    recent_run = history["recent_runs"][0]
    assert recent_run["id"] == run["id"]
    assert recent_run["run_name"] == "E2E fixture workflow"
    assert recent_run["status"] == "completed"
    assert recent_run["selected_sources"] == [FIXTURE_SOURCE]
    assert recent_run["selected_categories"] == ["it", "logistics"]
    assert recent_run["discovered_count"] == 3
    assert sum(point["runs"] for point in history["timeline"]) == 1
    assert sum(point["discovered"] for point in history["timeline"]) == 3

    # 6. CSV export respects the directory filters and attribution -------------
    export_response = client.get(
        "/api/export/companies.csv",
        params={"category": "logistics", "sort_by": "name", "sort_order": "asc"},
    )
    assert export_response.status_code == 200
    assert export_response.headers["content-type"].startswith("text/csv")
    assert "attachment" in export_response.headers["content-disposition"]
    assert ".csv" in export_response.headers["content-disposition"]
    assert export_response.headers["x-export-rows"] == "2"
    assert export_response.headers["x-export-total"] == "2"
    assert export_response.headers["x-export-limited"] == "false"
    assert export_response.headers.get("x-request-id")
    fieldnames, rows = _parse_csv(export_response.content)
    assert fieldnames == EXPORT_COLUMNS
    assert [row["name"] for row in rows] == [KARGO, LOGISTIKA]
    for row in rows:
        assert row["category"] == "logistics"
        assert row["category_label"] == "Transportation & Logistics"
        assert row["city"] == "Novi Sad"
        assert row["sources"] == FIXTURE_SOURCE_NAME
        assert row["verification_status"] == "discovered"
        assert row["discovery_status"] == "discovered"
        assert int(row["company_id"]) in company_ids_by_name.values()

    email_export = client.get(
        "/api/export/companies.csv",
        params={"has_email": "true", "sort_by": "name", "sort_order": "asc"},
    )
    assert email_export.status_code == 200
    assert email_export.headers["x-export-rows"] == "2"
    email_rows = _parse_csv(email_export.content)[1]
    assert [row["name"] for row in email_rows] == [LOGISTIKA, SOFTVER]
    softver_row = email_rows[1]
    assert softver_row["primary_email"] == "office@fixture-softver.example"
    assert softver_row["primary_phone"] == "+381210001001"
    assert softver_row["sources"] == FIXTURE_SOURCE_NAME
    assert softver_row["source_urls"] == "https://fixture-softver.example"

    selected_export = client.get(
        "/api/export/companies.csv",
        params={
            "ids": [softver_id, company_ids_by_name[LOGISTIKA]],
            "sort_by": "name",
            "sort_order": "asc",
        },
    )
    assert selected_export.status_code == 200
    assert selected_export.headers["x-export-rows"] == "2"
    assert [row["name"] for row in _parse_csv(selected_export.content)[1]] == [
        LOGISTIKA,
        SOFTVER,
    ]
