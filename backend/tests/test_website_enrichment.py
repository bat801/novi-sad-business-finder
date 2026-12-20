"""Tests for Phase 4 website enrichment: API, job execution and discovery.

Every crawled HTTP request is mocked with ``respx`` and DNS resolution is
monkeypatched to a public address. No test contacts a real website or source.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.discovery.base import AdapterResult, DiscoveryRequest
from app.discovery.engine import execute_run
from app.discovery.fixture import FIXTURE_SOURCE_NAME, FixtureAdapter
from app.discovery.registry import registry
from app.models import (
    Company,
    DiscoveryRun,
    DiscoveryRunCompany,
    DiscoveryRunStep,
    Source,
    WebsiteEnrichmentJob,
)
from app.models.enums import DiscoveryRunStatus, RunStepStatus
from app.services import website_enrichment as enrichment_service
from app.workers.tasks import (
    execute_discovery_run,
    execute_website_enrichment_job,
)

PUBLIC_IP = "93.184.216.34"


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch):
    import app.core.security as security

    monkeypatch.setattr(security, "_default_resolver", lambda host, port: [PUBLIC_IP])


# --- Helpers -----------------------------------------------------------------


def _response(title: str, body: str, *, description: str | None = None) -> httpx.Response:
    head = f"<title>{title}</title>"
    if description:
        head += f'<meta name="description" content="{description}">'
    return httpx.Response(
        200,
        text=f"<html><head>{head}</head><body>{body}</body></html>",
        headers={"content-type": "text/html; charset=utf-8"},
    )


def _robots_missing(mock, origin: str) -> None:
    mock.get(f"{origin}/robots.txt").mock(
        return_value=httpx.Response(
            404,
            text="<html>not found</html>",
            headers={"content-type": "text/html"},
        )
    )


def _create_company(client, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"name": "Firma Softver DOO", **overrides}
    response = client.post("/api/companies", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _company(client, company_id: int) -> dict[str, Any]:
    response = client.get(f"/api/companies/{company_id}")
    assert response.status_code == 200, response.text
    return response.json()


def _contacts_by_key(detail: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (contact["contact_type"], contact["normalized_value"]): contact
        for contact in detail["contacts"]
    }


def _summary_contacts(job: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (item["contact_type"], item["normalized_value"]): item
        for item in job["summary"]["contacts"]
    }


def _job_count(company_id: int | None = None) -> int:
    with SessionLocal() as session:
        stmt = select(func.count()).select_from(WebsiteEnrichmentJob)
        if company_id is not None:
            stmt = stmt.where(WebsiteEnrichmentJob.company_id == company_id)
        return int(session.scalar(stmt) or 0)


def _insert_pending_job(
    company_id: int, *, website_url: str, website_domain: str
) -> int:
    with SessionLocal() as session:
        job = WebsiteEnrichmentJob(
            company_id=company_id,
            requested_url=None,
            website_url=website_url,
            website_domain=website_domain,
            status="pending",
            pages_fetched=0,
            origin="company_detail",
        )
        session.add(job)
        session.commit()
        return job.id


HOME_HTML = _response(
    "Firma Softver DOO",
    """
    <h1>Firma Softver DOO</h1>
    <p>Firma Softver je softverska kompanija.</p>
    <a href="/kontakt">Kontakt</a>
    """,
    description="Firma Softver builds custom software.",
).text


KONTAKT_HTML = _response(
    "Kontakt - Firma Softver DOO",
    """
    <h1>Kontakt</h1>
    <p>Email: Office@Firma.example</p>
    <a href="mailto:podrska@firma.example?subject=Hi">Podrska</a>
    <a href="tel:+381111234567">+381 11 123 4567</a>
    <p>Mobilni: 064 123 4567</p>
    <p>Fax: +381 60 123 4567</p>
    <a href="https://www.linkedin.com/company/firma-softver/">LinkedIn</a>
    <a href="https://www.instagram.com/firmasoftver/">Instagram</a>
    <a href="https://www.facebook.com/unrelatedbrand">Facebook</a>
    <a href="https://twitter.com/firma">Twitter</a>
    <a href="https://www.facebook.com/share.php?u=x">Share</a>
    <address>Bulevar Oslobođenja 10, Novi Sad</address>
    """,
).text


def _mock_firma_site(mock) -> None:
    _robots_missing(mock, "https://firma.example")
    mock.get("https://firma.example/").mock(
        return_value=httpx.Response(
            200, text=HOME_HTML, headers={"content-type": "text/html; charset=utf-8"}
        )
    )
    mock.get("https://firma.example/kontakt").mock(
        return_value=httpx.Response(
            200,
            text=KONTAKT_HTML,
            headers={"content-type": "text/html; charset=utf-8"},
        )
    )


def _fixture_home_html(company_name: str, body: str) -> str:
    return (
        f"<html><head><title>{company_name}</title>"
        f'<meta name="description" content="Synthetic fixture website for {company_name}.">'
        f"</head><body><h1>{company_name}</h1>{body}</body></html>"
    )


SOFTVER_FIXTURE_HTML = _fixture_home_html(
    "Fixture Softver Studio DOO (synthetic)",
    """
    <p>Email: office@fixture-softver.example</p>
    <a href="tel:+381210001001">+381 21 000 1001</a>
    <p>Prodaja: prodaja@fixture-softver.example</p>
    <a href="https://www.linkedin.com/company/fixture-softver">LinkedIn</a>
    """,
)

LOGISTIKA_FIXTURE_HTML = _fixture_home_html(
    "Fixture Logistika Transport DOO (synthetic)",
    """
    <p>Email: dispatch@fixture-logistika.example</p>
    <a href="tel:+381210001002">+381 21 000 1002</a>
    """,
)

KARGO_FIXTURE_HTML = _fixture_home_html(
    "Fixture Kargo Servis DOO (synthetic)",
    '<a href="tel:+381210001003">+381 21 000 1003</a>',
)


def _mock_fixture_sites(mock, *, only_softver: bool = False) -> None:
    for origin, html in (
        ("https://fixture-softver.example", SOFTVER_FIXTURE_HTML),
        ("https://fixture-logistika.example", LOGISTIKA_FIXTURE_HTML),
        ("https://fixture-kargo.example", KARGO_FIXTURE_HTML),
    ):
        if only_softver and origin != "https://fixture-softver.example":
            continue
        _robots_missing(mock, origin)
        mock.get(f"{origin}/").mock(
            return_value=httpx.Response(
                200, text=html, headers={"content-type": "text/html; charset=utf-8"}
            )
        )


def _discovery_payload(
    *,
    name: str = "Fixture discovery",
    sources: list[str] | None = None,
    categories: list[str] | None = None,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "run_name": name,
        "categories": categories if categories is not None else ["it", "logistics"],
        "selected_sources": sources if sources is not None else ["fixture"],
        "options": options if options is not None else {},
    }


def _create_run(client, **overrides: Any) -> dict[str, Any]:
    response = client.post("/api/discovery/runs", json=_discovery_payload(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


def _links_by_company(run: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {item["company_id"]: item for item in run["companies"]}


# --- Company detail enrichment API -------------------------------------------


def test_website_enrichment_happy_path_extracts_contacts_with_provenance(client):
    company = _create_company(client, website="https://firma.example")
    company_id = company["id"]

    with respx.mock(assert_all_called=False) as mock:
        _mock_firma_site(mock)
        response = client.post(f"/api/companies/{company_id}/website-enrichment")

    assert response.status_code == 202, response.text
    job = response.json()
    assert job["status"] == "completed"
    assert job["origin"] == "company_detail"
    assert job["discovery_run_id"] is None
    assert job["requested_url"] is None
    assert job["website_url"] == "https://firma.example"
    assert job["website_domain"] == "firma.example"
    assert job["error_code"] is None
    assert job["pages_fetched"] == 2
    assert job["identity_matched"] is True
    assert job["identity_evidence"]["matched"] is True

    summary = job["summary"]
    assert summary["pages_fetched"] == 2
    assert summary["identity_matched"] is True
    assert summary["source_linked"] is True
    assert summary["company_fields_updated"] == [
        "description",
        "address",
        "verification_status",
    ]
    assert summary["contacts_added"] == 7
    assert summary["contacts_added_by_type"] == {
        "email": 2,
        "phone": 2,
        "linkedin": 1,
        "instagram": 1,
        "facebook": 1,
    }
    assert summary["contacts_upgraded"] == 0
    assert summary["contacts_unchanged"] == 0
    assert summary["contacts_processed"] == 7
    assert [page["url"] for page in summary["pages"]] == [
        "https://firma.example/",
        "https://firma.example/kontakt",
    ]
    assert any("facebook.com/unrelatedbrand" in warning for warning in job["warnings"])

    processed = _summary_contacts(job)
    assert set(processed) == {
        ("email", "office@firma.example"),
        ("email", "podrska@firma.example"),
        ("phone", "+381111234567"),
        ("phone", "+381641234567"),
        ("linkedin", "https://www.linkedin.com/company/firma-softver"),
        ("instagram", "https://www.instagram.com/firmasoftver"),
        ("facebook", "https://www.facebook.com/unrelatedbrand"),
    }
    assert all(
        item["source_url"] == "https://firma.example/kontakt"
        for item in processed.values()
    )
    assert processed[("facebook", "https://www.facebook.com/unrelatedbrand")][
        "verification_status"
    ] == "needs_review"
    assert processed[("linkedin", "https://www.linkedin.com/company/firma-softver")][
        "verification_status"
    ] == "source_confirmed"

    detail = _company(client, company_id)
    assert detail["description"] == "Firma Softver builds custom software."
    assert detail["address"] == "Bulevar Oslobođenja 10, Novi Sad"
    assert detail["website"] == "https://firma.example"
    assert detail["verification_status"] == "source_confirmed"
    assert detail["discovery_status"] == "manual"
    assert detail["needs_review"] is False

    contacts = _contacts_by_key(detail)
    assert set(contacts) == set(processed)
    expected_statuses = {
        ("email", "office@firma.example"): "source_confirmed",
        ("email", "podrska@firma.example"): "source_confirmed",
        ("phone", "+381111234567"): "source_confirmed",
        ("phone", "+381641234567"): "source_confirmed",
        ("linkedin", "https://www.linkedin.com/company/firma-softver"): "source_confirmed",
        ("instagram", "https://www.instagram.com/firmasoftver"): "source_confirmed",
        ("facebook", "https://www.facebook.com/unrelatedbrand"): "needs_review",
    }
    for key, status_value in expected_statuses.items():
        contact = contacts[key]
        assert contact["verification_status"] == status_value
        assert contact["source_name"] == "Official company website"
        assert contact["source_url"] == "https://firma.example/kontakt"
        assert contact["last_verified_at"] is None
    assert contacts[("phone", "+381111234567")]["value"] == "+381 11 123 4567"
    assert contacts[("phone", "+381641234567")]["value"] == "064 123 4567"
    assert contacts[("linkedin", "https://www.linkedin.com/company/firma-softver")][
        "value"
    ] == "https://www.linkedin.com/company/firma-softver"
    assert contacts[("instagram", "https://www.instagram.com/firmasoftver")]["value"] == (
        "https://www.instagram.com/firmasoftver"
    )

    website_sources = [
        source
        for source in detail["sources"]
        if source["source_name"] == "Official company website"
    ]
    assert len(website_sources) == 1
    assert website_sources[0]["source_record_id"] == "firma.example"
    assert website_sources[0]["source_url"] == "https://firma.example"

    history = detail["verification_history"]
    website_history = [
        entry
        for entry in history
        if entry["verification_source"] == "website:firma.example"
    ]
    website_fields = {entry["field_name"] for entry in website_history}
    assert {"description", "address", "verification_status"} <= website_fields
    assert "contact:email" in website_fields
    assert "contact:phone" in website_fields
    assert "contact:linkedin" in website_fields
    status_entry = next(
        entry for entry in website_history if entry["field_name"] == "verification_status"
    )
    assert status_entry["old_value"] == "unverified"
    assert status_entry["new_value"] == "source_confirmed"

    listed = client.get(f"/api/companies/{company_id}/website-enrichment")
    assert listed.status_code == 200, listed.text
    listed_items = listed.json()
    assert len(listed_items) == 1
    assert listed_items[0]["id"] == job["id"]
    assert listed_items[0]["status"] == "completed"

    fetched = client.get(
        f"/api/companies/{company_id}/website-enrichment/{job['id']}"
    )
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["id"] == job["id"]


def test_explicit_website_url_fills_missing_website_and_links_source(client):
    company = _create_company(client, name="Firma Softver DOO")
    assert company["website"] is None
    company_id = company["id"]

    with respx.mock(assert_all_called=False) as mock:
        _mock_firma_site(mock)
        response = client.post(
            f"/api/companies/{company_id}/website-enrichment",
            json={"website_url": "https://firma.example"},
        )

    assert response.status_code == 202, response.text
    job = response.json()
    assert job["status"] == "completed"
    assert job["requested_url"] == "https://firma.example"
    assert job["website_url"] == "https://firma.example"
    assert job["website_domain"] == "firma.example"
    assert job["identity_matched"] is True
    assert job["summary"]["company_fields_updated"] == [
        "description",
        "address",
        "website",
        "verification_status",
    ]

    detail = _company(client, company_id)
    assert detail["website"] == "https://firma.example"
    assert detail["website_domain"] == "firma.example"
    assert detail["verification_status"] == "source_confirmed"
    assert any(
        source["source_name"] == "Official company website"
        and source["source_record_id"] == "firma.example"
        for source in detail["sources"]
    )
    contacts = _contacts_by_key(detail)
    assert contacts[("email", "office@firma.example")]["verification_status"] == (
        "source_confirmed"
    )


def test_manual_fields_are_not_overwritten_by_enrichment(client):
    company = _create_company(client, website="https://firma.example")
    company_id = company["id"]
    patched = client.patch(
        f"/api/companies/{company_id}",
        json={
            "description": "Manual description",
            "address": "Manual address 5, Novi Sad",
        },
    )
    assert patched.status_code == 200, patched.text
    assert {"website", "description", "address"} <= set(
        patched.json()["manual_fields"]
    )

    with respx.mock(assert_all_called=False) as mock:
        _robots_missing(mock, "https://firma.example")
        mock.get("https://firma.example/").mock(
            return_value=_response(
                "Firma Softver DOO",
                """
                <h1>Firma Softver DOO</h1>
                <p>Email: office@firma.example</p>
                <address>Scraped address 9, Novi Sad</address>
                """,
                description="Scraped description that must not replace manual text.",
            )
        )
        response = client.post(f"/api/companies/{company_id}/website-enrichment")

    assert response.status_code == 202, response.text
    job = response.json()
    assert job["status"] == "completed"
    assert job["identity_matched"] is True
    assert job["summary"]["company_fields_updated"] == ["verification_status"]

    detail = _company(client, company_id)
    assert detail["description"] == "Manual description"
    assert detail["address"] == "Manual address 5, Novi Sad"
    assert detail["website"] == "https://firma.example"
    assert detail["verification_status"] == "source_confirmed"
    assert any(
        source["source_name"] == "Official company website"
        for source in detail["sources"]
    )
    assert ("email", "office@firma.example") in _contacts_by_key(detail)


def test_existing_contacts_upgrade_only_when_not_human_protected(client):
    company = _create_company(
        client,
        website="https://firma.example",
        emails=[
            "office@firma.example",
            "sales@firma.example",
            "bad@firma.example",
        ],
        phones=["64 123 4567"],
    )
    company_id = company["id"]
    initial = _contacts_by_key(_company(client, company_id))
    office_id = initial[("email", "office@firma.example")]["id"]
    bad_id = initial[("email", "bad@firma.example")]["id"]
    phone_id = initial[("phone", "+381641234567")]["id"]
    for contact_id, status_value in (
        (office_id, "verified"),
        (bad_id, "invalid"),
        (phone_id, "verified"),
    ):
        patched = client.patch(
            f"/api/contacts/{contact_id}",
            json={"verification_status": status_value},
        )
        assert patched.status_code == 200, patched.text

    with respx.mock(assert_all_called=False) as mock:
        _robots_missing(mock, "https://firma.example")
        mock.get("https://firma.example/").mock(
            return_value=_response(
                "Firma Softver DOO",
                """
                <h1>Firma Softver DOO</h1>
                <p>office@firma.example sales@firma.example bad@firma.example
                prodaja@firma.example</p>
                <a href="tel:+381641234567">+381 64 123 4567</a>
                """,
            )
        )
        response = client.post(f"/api/companies/{company_id}/website-enrichment")

    assert response.status_code == 202, response.text
    job = response.json()
    assert job["status"] == "completed"
    assert job["identity_matched"] is True
    summary = job["summary"]
    assert summary["contacts_added"] == 1
    assert summary["contacts_upgraded"] == 1
    assert summary["contacts_unchanged"] == 3
    assert summary["contacts_processed"] == 5

    processed = _summary_contacts(job)
    assert processed[("email", "office@firma.example")]["outcome"] == "existing"
    assert processed[("email", "bad@firma.example")]["outcome"] == "existing"
    assert processed[("email", "sales@firma.example")]["outcome"] == "upgraded"
    assert processed[("phone", "+381641234567")]["outcome"] == "existing"
    assert processed[("email", "prodaja@firma.example")]["outcome"] == "added"

    detail = _company(client, company_id)
    contacts = _contacts_by_key(detail)
    assert len(detail["contacts"]) == 5
    assert contacts[("email", "office@firma.example")]["verification_status"] == "verified"
    assert contacts[("email", "bad@firma.example")]["verification_status"] == "invalid"
    assert contacts[("email", "sales@firma.example")]["verification_status"] == (
        "source_confirmed"
    )
    assert contacts[("email", "prodaja@firma.example")]["verification_status"] == (
        "source_confirmed"
    )
    assert contacts[("email", "prodaja@firma.example")]["source_url"] == (
        "https://firma.example/"
    )
    assert contacts[("phone", "+381641234567")]["verification_status"] == "verified"
    assert summary["contacts_added_by_type"] == {"email": 1}


def test_identity_mismatch_marks_new_contacts_for_review_without_field_updates(client):
    company = _create_company(
        client, name="Firma Alfa DOO", website="https://unrelated.example"
    )
    company_id = company["id"]

    with respx.mock(assert_all_called=False) as mock:
        _robots_missing(mock, "https://unrelated.example")
        mock.get("https://unrelated.example/").mock(
            return_value=_response(
                "Unrelated Bakery",
                """
                <h1>Fresh bread</h1>
                <p>Fresh bread and pastries every morning.</p>
                <p>Contact: hello@unrelated.example</p>
                <a href="tel:+381641234567">+381 64 123 4567</a>
                """,
            )
        )
        response = client.post(f"/api/companies/{company_id}/website-enrichment")

    assert response.status_code == 202, response.text
    job = response.json()
    assert job["status"] == "completed"
    assert job["identity_matched"] is False
    assert job["identity_evidence"]["matched"] is False
    assert job["summary"]["company_fields_updated"] == []
    assert job["summary"]["source_linked"] is False
    assert job["summary"]["contacts_added"] == 2
    assert any(
        "does not clearly match the company name" in warning
        for warning in job["warnings"]
    )
    assert all(
        item["verification_status"] == "needs_review"
        for item in job["summary"]["contacts"]
    )

    detail = _company(client, company_id)
    assert detail["description"] is None
    assert detail["address"] is None
    assert detail["website"] == "https://unrelated.example"
    assert detail["verification_status"] == "unverified"
    assert detail["discovery_status"] == "manual"
    assert {
        source["source_name"] for source in detail["sources"]
    } == {"Manual entry"}
    contacts = _contacts_by_key(detail)
    assert set(contacts) == {
        ("email", "hello@unrelated.example"),
        ("phone", "+381641234567"),
    }
    for contact in contacts.values():
        assert contact["verification_status"] == "needs_review"
        assert contact["source_name"] == "Official company website"
        assert contact["source_url"] == "https://unrelated.example/"


# --- Validation, conflicts and queue failures --------------------------------


def test_website_enrichment_validation_errors(client):
    company = _create_company(client, name="No Website Firma DOO")
    company_id = company["id"]

    cases = [
        ({}, "no_website"),
        ({"website_url": "   "}, "invalid_website_url"),
        ({"website_url": "not a url"}, "invalid_website_url"),
        ({"website_url": "ftp://firma.example"}, "invalid_website_url"),
        (
            {"website_url": "https://www.facebook.com/socialonlyfirma"},
            "website_not_crawlable",
        ),
        (
            {"website_url": "https://www.linkedin.com/company/firma-softver"},
            "website_not_crawlable",
        ),
        ({"website_url": "http://127.0.0.1/"}, "unsafe_website_url"),
        (
            {"website_url": "http://169.254.169.254/latest/meta-data/"},
            "unsafe_website_url",
        ),
        ({"website_url": "http://internal.local/"}, "unsafe_website_url"),
        ({"website_url": "https://firma.example:8443/"}, "unsafe_website_url"),
    ]
    for payload, expected_code in cases:
        response = client.post(
            f"/api/companies/{company_id}/website-enrichment", json=payload
        )
        assert response.status_code == 422, (payload, response.text)
        error = response.json()["error"]
        assert error["code"] == expected_code, (payload, error)
    assert _job_count() == 0


def test_stored_unsafe_or_non_crawlable_website_is_rejected(client):
    company = _create_company(client)
    company_id = company["id"]

    with SessionLocal() as session:
        row = session.get(Company, company_id)
        assert row is not None
        row.website = "http://127.0.0.1/"
        row.website_domain = "127.0.0.1"
        session.commit()

    unsafe = client.post(f"/api/companies/{company_id}/website-enrichment")
    assert unsafe.status_code == 422, unsafe.text
    assert unsafe.json()["error"]["code"] == "unsafe_website_url"

    with SessionLocal() as session:
        row = session.get(Company, company_id)
        assert row is not None
        row.website = "https://facebook.com/socialonlyfirma"
        row.website_domain = "facebook.com"
        session.commit()

    not_crawlable = client.post(f"/api/companies/{company_id}/website-enrichment")
    assert not_crawlable.status_code == 422, not_crawlable.text
    assert not_crawlable.json()["error"]["code"] == "website_not_crawlable"
    assert _job_count() == 0


def test_website_enrichment_missing_company_and_job_return_404(client):
    missing_list = client.get("/api/companies/999999/website-enrichment")
    assert missing_list.status_code == 404
    assert missing_list.json()["error"]["code"] == "not_found"

    missing_post = client.post("/api/companies/999999/website-enrichment", json={})
    assert missing_post.status_code == 404

    missing_job = client.get("/api/companies/999999/website-enrichment/1")
    assert missing_job.status_code == 404

    company = _create_company(client)
    no_job = client.get(f"/api/companies/{company['id']}/website-enrichment/999")
    assert no_job.status_code == 404
    assert _job_count() == 0


def test_active_enrichment_job_conflicts_and_can_be_inspected(client, monkeypatch):
    company = _create_company(client, website="https://firma.example")
    company_id = company["id"]
    other = _create_company(client, name="Druga Firma DOO")
    other_id = other["id"]

    calls: list[int] = []

    def _fake_delay(job_id: int) -> SimpleNamespace:
        calls.append(job_id)
        return SimpleNamespace(id="task-pending-1")

    monkeypatch.setattr(execute_website_enrichment_job, "delay", _fake_delay)

    first = client.post(f"/api/companies/{company_id}/website-enrichment")
    assert first.status_code == 202, first.text
    pending = first.json()
    assert pending["status"] == "pending"
    assert pending["origin"] == "company_detail"
    assert pending["pages_fetched"] == 0
    assert pending["website_url"] == "https://firma.example"
    assert pending["website_domain"] == "firma.example"
    assert calls == [pending["id"]]

    with SessionLocal() as session:
        row = session.get(WebsiteEnrichmentJob, pending["id"])
        assert row is not None
        assert row.status == "pending"
        assert row.celery_task_id == "task-pending-1"

    second = client.post(f"/api/companies/{company_id}/website-enrichment")
    assert second.status_code == 409, second.text
    error = second.json()["error"]
    assert error["code"] == "conflict"
    assert error["details"]["job_id"] == pending["id"]

    listed = client.get(f"/api/companies/{company_id}/website-enrichment")
    assert listed.status_code == 200
    items = listed.json()
    assert len(items) == 1
    assert items[0]["id"] == pending["id"]
    assert items[0]["status"] == "pending"

    fetched = client.get(
        f"/api/companies/{company_id}/website-enrichment/{pending['id']}"
    )
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "pending"

    wrong_company = client.get(
        f"/api/companies/{other_id}/website-enrichment/{pending['id']}"
    )
    assert wrong_company.status_code == 404


def test_queue_dispatch_failure_marks_job_failed_and_returns_503(client, monkeypatch):
    company = _create_company(client, website="https://firma.example")
    company_id = company["id"]

    def _raise_queue(*args, **kwargs):
        raise RuntimeError("redis unavailable")

    monkeypatch.setattr(execute_website_enrichment_job, "delay", _raise_queue)

    response = client.post(f"/api/companies/{company_id}/website-enrichment")
    assert response.status_code == 503, response.text
    error = response.json()["error"]
    assert error["code"] == "queue_unavailable"
    job_id = error["details"]["job_id"]

    with SessionLocal() as session:
        job = session.get(WebsiteEnrichmentJob, job_id)
        assert job is not None
        assert job.status == "failed"
        assert job.error_code == "queue_unavailable"
        assert "could not be queued" in (job.error_message or "").lower()
        assert job.completed_at is not None
        assert job.celery_task_id is None
        assert job.summary is None

    fetched = client.get(f"/api/companies/{company_id}/website-enrichment/{job_id}")
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "failed"
    assert fetched.json()["error_code"] == "queue_unavailable"

    detail = _company(client, company_id)
    assert detail["verification_status"] == "unverified"
    assert detail["contacts"] == []


def test_celery_task_records_crash_bookkeeping(client, monkeypatch):
    company = _create_company(client, website="https://firma.example")
    job_id = _insert_pending_job(
        company["id"],
        website_url="https://firma.example",
        website_domain="firma.example",
    )

    def _crash(job_id: int, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(enrichment_service, "execute_enrichment_job", _crash)
    execute_website_enrichment_job(job_id)

    with SessionLocal() as session:
        job = session.get(WebsiteEnrichmentJob, job_id)
        assert job is not None
        assert job.status == "failed"
        assert job.error_code == "internal_error"
        assert "RuntimeError" in (job.error_message or "")
        assert "unexpectedly" in (job.error_message or "")
        assert job.completed_at is not None


@pytest.mark.parametrize(
    ("kwargs", "expected_code"),
    [
        (
            {
                "status_code": 404,
                "text": '{"detail": "not json api"}',
                "headers": {"content-type": "text/html"},
            },
            "http_error",
        ),
        (
            {
                "status_code": 200,
                "json": {"contact": "office@firma.example"},
            },
            "unsupported_content_type",
        ),
    ],
)
def test_crawl_failures_are_persisted_without_parsing_error_pages(
    client, kwargs, expected_code
):
    company = _create_company(client, website="https://firma.example")
    company_id = company["id"]

    with respx.mock(assert_all_called=False) as mock:
        _robots_missing(mock, "https://firma.example")
        mock.get("https://firma.example/").mock(
            return_value=httpx.Response(**kwargs)
        )
        response = client.post(f"/api/companies/{company_id}/website-enrichment")

    assert response.status_code == 202, response.text
    job = response.json()
    assert job["status"] == "failed"
    assert job["error_code"] == expected_code
    assert job["pages_fetched"] == 0
    assert job["identity_matched"] is None
    assert job["summary"] is None
    if expected_code == "http_error":
        assert "404" in (job["error_message"] or "")

    detail = _company(client, company_id)
    assert detail["verification_status"] == "unverified"
    assert detail["contacts"] == []
    assert detail["description"] is None
    assert {source["source_name"] for source in detail["sources"]} == {"Manual entry"}


def test_cancelled_crawl_discards_partial_extraction(client):
    company = _create_company(client, website="https://firma.example")
    company_id = company["id"]
    job_id = _insert_pending_job(
        company_id,
        website_url="https://firma.example",
        website_domain="firma.example",
    )
    calls = {"count": 0}

    def cancel_check() -> bool:
        calls["count"] += 1
        return calls["count"] >= 2

    with respx.mock(assert_all_called=False) as mock:
        _robots_missing(mock, "https://firma.example")
        home = mock.get("https://firma.example/").mock(
            return_value=_response(
                "Firma Softver DOO",
                """
                <h1>Firma Softver DOO</h1>
                <p>Email: office@firma.example</p>
                <a href="/kontakt">Kontakt</a>
                """,
            )
        )
        kontakt = mock.get("https://firma.example/kontakt").mock(
            return_value=_response("Kontakt", "<p>kontakt@firma.example</p>")
        )
        outcome = enrichment_service.execute_enrichment_job(
            job_id, cancel_check=cancel_check
        )

    assert outcome.status == "cancelled"
    assert outcome.pages_fetched == 0
    assert outcome.summary is None
    assert "cancelled" in (outcome.error_message or "").lower()
    assert home.call_count == 1
    assert kontakt.call_count == 0

    with SessionLocal() as session:
        job = session.get(WebsiteEnrichmentJob, job_id)
        assert job is not None
        assert job.status == "cancelled"
        assert job.pages_fetched == 0
        assert job.summary is None
        assert job.identity_matched is None
        assert job.warnings == []
        assert job.completed_at is not None

    detail = _company(client, company_id)
    assert detail["verification_status"] == "unverified"
    assert detail["contacts"] == []
    assert detail["description"] is None
    assert {source["source_name"] for source in detail["sources"]} == {"Manual entry"}
    assert not any(
        entry["verification_source"].startswith("website:")
        for entry in detail["verification_history"]
    )


# --- Discovery integration ----------------------------------------------------


def test_discovery_without_enrichment_keeps_source_ingested_statuses(client):
    run = _create_run(
        client,
        name="Discovery without enrichment",
        options={"enrich_websites": False},
    )

    assert run["status"] == "completed"
    assert run["discovered_count"] == 3
    progress = run["progress"]
    assert progress["enrichment_enabled"] is False
    assert progress["enrichment_total"] == 0
    assert progress["enrichment_processed"] == 0
    assert progress["enrichment_completed"] == 0
    assert progress["enrichment_needs_review"] == 0
    assert progress["enrichment_failed"] == 0
    assert progress["enrichment_skipped"] == 0
    assert progress["current_enrichment"] is None
    assert "Website enrichment:" not in progress["message"]

    for link in run["companies"]:
        assert link["enrichment_status"] == "source_ingested"
        assert link["enrichment_error"] is None
    assert _job_count() == 0


def test_fixture_discovery_enriches_websites_inline_and_tracks_progress(client):
    with respx.mock(assert_all_called=False) as mock:
        _mock_fixture_sites(mock)
        run = _create_run(
            client,
            name="Fixture enrichment",
            options={"enrich_websites": True},
        )

    assert run["status"] == "completed"
    assert run["discovered_count"] == 3
    progress = run["progress"]
    assert progress["enrichment_enabled"] is True
    assert progress["enrichment_total"] == 3
    assert progress["enrichment_processed"] == 3
    assert progress["enrichment_completed"] == 3
    assert progress["enrichment_needs_review"] == 0
    assert progress["enrichment_failed"] == 0
    assert progress["enrichment_skipped"] == 0
    assert progress["current_enrichment"] is None
    assert progress["stage"] == "completed"
    assert "Website enrichment: 3 enriched, 0 need review, 0 failed, 0 skipped." in (
        progress["message"]
    )

    links = _links_by_company(run)
    assert len(links) == 3
    for link in links.values():
        assert link["enrichment_status"] == "website_enriched"
        assert link["enrichment_error"] is None
        assert link["enriched_at"] is not None
        assert link["verification_status"] == "source_confirmed"

    with SessionLocal() as session:
        jobs = list(
            session.scalars(
                select(WebsiteEnrichmentJob).order_by(WebsiteEnrichmentJob.id.asc())
            ).all()
        )
    assert len(jobs) == 3
    assert all(job.status == "completed" for job in jobs)
    assert all(job.origin == "discovery" for job in jobs)
    assert all(job.discovery_run_id == run["id"] for job in jobs)
    assert all(job.error_code is None for job in jobs)
    jobs_by_domain = {job.website_domain: job for job in jobs}
    assert set(jobs_by_domain) == {
        "fixture-softver.example",
        "fixture-logistika.example",
        "fixture-kargo.example",
    }
    softver_job = jobs_by_domain["fixture-softver.example"]
    assert softver_job.pages_fetched == 1
    assert softver_job.identity_matched is True
    assert softver_job.summary["contacts_added"] == 2
    assert softver_job.summary["contacts_upgraded"] == 2
    assert softver_job.summary["contacts_unchanged"] == 0
    assert softver_job.summary["pages"][0]["url"] == "https://fixture-softver.example/"
    assert jobs_by_domain["fixture-logistika.example"].summary["contacts_added"] == 0
    assert jobs_by_domain["fixture-logistika.example"].summary["contacts_upgraded"] == 2
    assert jobs_by_domain["fixture-kargo.example"].summary["contacts_added"] == 0
    assert jobs_by_domain["fixture-kargo.example"].summary["contacts_upgraded"] == 1

    softver_id = next(
        link["company_id"]
        for link in run["companies"]
        if link["name"] == "Fixture Softver Studio DOO (synthetic)"
    )
    detail = _company(client, softver_id)
    assert detail["verification_status"] == "source_confirmed"
    assert detail["discovery_status"] == "enriched"
    website_sources = [
        source
        for source in detail["sources"]
        if source["source_name"] == "Official company website"
    ]
    assert len(website_sources) == 1
    assert website_sources[0]["source_record_id"] == "fixture-softver.example"
    assert website_sources[0]["source_url"] == "https://fixture-softver.example"

    contacts = _contacts_by_key(detail)
    office = contacts[("email", "office@fixture-softver.example")]
    assert office["verification_status"] == "source_confirmed"
    assert office["source_name"] == FIXTURE_SOURCE_NAME
    phone = contacts[("phone", "+381210001001")]
    # The fixture adapter stores normalized values as display values, so the
    # enrichment pass keeps the existing contact value untouched.
    assert phone["value"] == "+381210001001"
    assert phone["verification_status"] == "source_confirmed"
    assert phone["source_name"] == FIXTURE_SOURCE_NAME

    prodaja = contacts[("email", "prodaja@fixture-softver.example")]
    assert prodaja["verification_status"] == "source_confirmed"
    assert prodaja["source_name"] == "Official company website"
    assert prodaja["source_url"] == "https://fixture-softver.example/"
    linkedin = contacts[("linkedin", "https://www.linkedin.com/company/fixture-softver")]
    assert linkedin["verification_status"] == "source_confirmed"
    assert linkedin["value"] == "https://www.linkedin.com/company/fixture-softver"
    assert linkedin["source_name"] == "Official company website"
    assert linkedin["source_url"] == "https://fixture-softver.example/"

    history = detail["verification_history"]
    website_history = [
        entry
        for entry in history
        if entry["verification_source"] == "website:fixture-softver.example"
    ]
    website_fields = {entry["field_name"] for entry in website_history}
    assert {"verification_status", "discovery_status"} <= website_fields
    status_entry = next(
        entry for entry in website_history if entry["field_name"] == "verification_status"
    )
    assert status_entry["old_value"] == "discovered"
    assert status_entry["new_value"] == "source_confirmed"
    discovery_entry = next(
        entry for entry in website_history if entry["field_name"] == "discovery_status"
    )
    assert discovery_entry["old_value"] == "discovered"
    assert discovery_entry["new_value"] == "enriched"


def test_mixed_source_run_isolates_no_website_and_non_crawlable_failures(client):
    osm_payload = {
        "elements": [
            {
                "type": "node",
                "id": 9201,
                "lat": 45.2551,
                "lon": 19.8452,
                "tags": {
                    "name": "Valid Firma DOO",
                    "office": "it",
                    "website": "https://valid-firma.example",
                },
            },
            {
                "type": "node",
                "id": 9202,
                "lat": 45.2553,
                "lon": 19.8454,
                "tags": {"name": "Bez Sajta DOO", "office": "it"},
            },
            {
                "type": "node",
                "id": 9203,
                "lat": 45.2555,
                "lon": 19.8456,
                "tags": {
                    "name": "Drustveni Profil DOO",
                    "office": "it",
                    "website": "https://www.facebook.com/socialonlyfirma",
                },
            },
        ]
    }

    with respx.mock(assert_all_called=False) as mock:
        for endpoint in (
            "https://overpass-a.test/api/interpreter",
            "https://overpass-b.test/api/interpreter",
        ):
            mock.post(endpoint).mock(
                return_value=httpx.Response(200, json=osm_payload)
            )
        _robots_missing(mock, "https://valid-firma.example")
        mock.get("https://valid-firma.example/").mock(
            return_value=_response(
                "Valid Firma DOO",
                """
                <h1>Valid Firma DOO</h1>
                <p>Email: office@valid-firma.example</p>
                <a href="tel:+381641234567">+381 64 123 4567</a>
                """,
            )
        )
        run = _create_run(
            client,
            name="Mixed OSM enrichment",
            sources=["openstreetmap"],
            categories=["it"],
            options={"enrich_websites": True},
        )

    assert run["status"] == "completed"
    assert run["discovered_count"] == 3
    assert run["new_company_count"] == 3
    progress = run["progress"]
    assert progress["enrichment_enabled"] is True
    assert progress["enrichment_total"] == 3
    assert progress["enrichment_processed"] == 3
    assert progress["enrichment_completed"] == 1
    assert progress["enrichment_needs_review"] == 0
    assert progress["enrichment_failed"] == 1
    assert progress["enrichment_skipped"] == 1
    assert progress["current_enrichment"] is None
    assert "Website enrichment: 1 enriched, 0 need review, 1 failed, 1 skipped." in (
        progress["message"]
    )
    assert any(
        "Drustveni Profil DOO" in error_text for error_text in progress["errors"]
    )

    by_name = {item["name"]: item for item in run["companies"]}
    valid = by_name["Valid Firma DOO"]
    no_site = by_name["Bez Sajta DOO"]
    social = by_name["Drustveni Profil DOO"]
    assert valid["enrichment_status"] == "website_enriched"
    assert valid["enrichment_error"] is None
    assert valid["verification_status"] == "source_confirmed"
    assert no_site["enrichment_status"] == "website_skipped_no_website"
    assert "no official website" in (no_site["enrichment_error"] or "").lower()
    assert no_site["verification_status"] == "discovered"
    assert social["enrichment_status"] == "website_failed"
    assert "social media" in (social["enrichment_error"] or "").lower()

    assert _job_count() == 1
    with SessionLocal() as session:
        job = session.scalar(select(WebsiteEnrichmentJob))
        assert job is not None
        assert job.company_id == valid["company_id"]
        assert job.status == "completed"
        assert job.origin == "discovery"
        assert job.discovery_run_id == run["id"]
        assert job.summary["contacts_added"] == 2

    detail = _company(client, valid["company_id"])
    assert detail["verification_status"] == "source_confirmed"
    assert detail["discovery_status"] == "enriched"
    contacts = _contacts_by_key(detail)
    assert set(contacts) == {
        ("email", "office@valid-firma.example"),
        ("phone", "+381641234567"),
    }
    for contact in contacts.values():
        assert contact["verification_status"] == "source_confirmed"
        assert contact["source_name"] == "Official company website"
        assert contact["source_url"] == "https://valid-firma.example/"
    assert any(
        source["source_name"] == "Official company website"
        and source["source_record_id"] == "valid-firma.example"
        for source in detail["sources"]
    )

    no_site_detail = _company(client, no_site["company_id"])
    assert no_site_detail["verification_status"] == "discovered"
    assert no_site_detail["discovery_status"] == "discovered"
    social_detail = _company(client, social["company_id"])
    assert social_detail["verification_status"] == "discovered"
    assert not any(
        source["source_name"] == "Official company website"
        for source in social_detail["sources"]
    )


def test_discovery_enrichment_limit_skips_remaining_websites(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "discovery_enrichment_limit", 1)
    with respx.mock(assert_all_called=False) as mock:
        _mock_fixture_sites(mock, only_softver=True)
        run = _create_run(
            client,
            name="Limited enrichment",
            options={"enrich_websites": True},
        )

    assert run["status"] == "completed"
    progress = run["progress"]
    assert progress["enrichment_total"] == 3
    assert progress["enrichment_processed"] == 3
    assert progress["enrichment_completed"] == 1
    assert progress["enrichment_failed"] == 0
    assert progress["enrichment_skipped"] == 2
    by_name = {item["name"]: item for item in run["companies"]}
    assert by_name["Fixture Softver Studio DOO (synthetic)"][
        "enrichment_status"
    ] == "website_enriched"
    for name in (
        "Fixture Logistika Transport DOO (synthetic)",
        "Fixture Kargo Servis DOO (synthetic)",
    ):
        assert by_name[name]["enrichment_status"] == "website_skipped_limit"
        assert "limit" in (by_name[name]["enrichment_error"] or "").lower()
    assert _job_count() == 1


def test_discovery_cancellation_during_crawl_discards_partial_job(client):
    def _cancel_handler(request, *args, **kwargs):
        with SessionLocal() as session:
            run = session.scalar(
                select(DiscoveryRun).order_by(DiscoveryRun.id.desc()).limit(1)
            )
            assert run is not None
            run.cancel_requested = True
            session.commit()
        return httpx.Response(
            200,
            text=SOFTVER_FIXTURE_HTML,
            headers={"content-type": "text/html; charset=utf-8"},
        )

    with respx.mock(assert_all_called=False) as mock:
        _robots_missing(mock, "https://fixture-softver.example")
        mock.get("https://fixture-softver.example/").mock(side_effect=_cancel_handler)
        run = _create_run(
            client,
            name="Cancelled enrichment",
            options={"enrich_websites": True},
        )

    assert run["status"] == "cancelled"
    assert run["cancel_requested"] is True
    progress = run["progress"]
    assert progress["enrichment_enabled"] is True
    assert progress["enrichment_total"] == 3
    assert progress["enrichment_processed"] == 3
    assert progress["enrichment_completed"] == 0
    assert progress["enrichment_failed"] == 0
    assert progress["enrichment_skipped"] == 3
    assert progress["stage"] == "cancelled"
    for link in run["companies"]:
        assert link["enrichment_status"] == "website_cancelled"
        assert link["enrichment_error"]
        assert link["verification_status"] == "discovered"

    with SessionLocal() as session:
        jobs = list(session.scalars(select(WebsiteEnrichmentJob)).all())
    assert len(jobs) == 1
    job = jobs[0]
    assert job.status == "cancelled"
    assert job.summary is None
    assert job.pages_fetched == 0
    assert job.website_domain == "fixture-softver.example"

    softver_id = next(
        link["company_id"]
        for link in run["companies"]
        if link["name"] == "Fixture Softver Studio DOO (synthetic)"
    )
    detail = _company(client, softver_id)
    assert detail["verification_status"] == "discovered"
    assert detail["discovery_status"] == "discovered"
    assert all(
        contact["verification_status"] == "discovered"
        for contact in detail["contacts"]
    )
    assert not any(
        source["source_name"] == "Official company website"
        for source in detail["sources"]
    )


def test_retry_resets_unfinished_enrichment_links_and_preserves_completed_ones(
    client, monkeypatch
):
    names = [
        "Alpha Softver DOO",
        "Beta Logistika DOO",
        "Gamma Kargo DOO",
        "Delta Konsalting DOO",
        "Epsilon Studio DOO",
        "Zeta Servis DOO",
    ]
    company_ids = [_create_company(client, name=name)["id"] for name in names]
    statuses = [
        "website_failed",
        "website_enriched",
        "website_skipped_limit",
        "source_ingested",
        "website_skipped_no_website",
        "website_needs_review",
    ]
    errors = {
        0: "old failure",
        2: "limit reached",
        4: "Company has no official website to scan.",
        5: "Needs manual review",
    }
    with SessionLocal() as session:
        run = DiscoveryRun(
            run_name="Retry enrichment run",
            target_city="Novi Sad",
            selected_categories=["it"],
            selected_sources=["fixture"],
            options={"geographic_scope": "city", "enrich_websites": True},
            status=DiscoveryRunStatus.FAILED.value,
            progress={},
        )
        session.add(run)
        session.flush()
        session.add(
            DiscoveryRunStep(
                run_id=run.id,
                source_name=FIXTURE_SOURCE_NAME,
                status=RunStepStatus.FAILED.value,
                error_message="Source failed",
            )
        )
        for company_id, status_value in zip(company_ids, statuses, strict=True):
            session.add(
                DiscoveryRunCompany(
                    run_id=run.id,
                    company_id=company_id,
                    is_new=True,
                    enrichment_status=status_value,
                    enrichment_error=errors.get(statuses.index(status_value)),
                )
            )
        session.commit()
        run_id = run.id

    monkeypatch.setattr(
        execute_discovery_run,
        "delay",
        lambda scheduled_id: SimpleNamespace(id=f"retry-task-{scheduled_id}"),
    )
    response = client.post(f"/api/discovery/runs/{run_id}/retry")
    assert response.status_code == 202, response.text
    retried = response.json()
    assert retried["status"] == "pending"
    assert retried["progress"]["enrichment_enabled"] is True
    assert retried["progress"]["enrichment_total"] == 0
    assert retried["steps"][0]["status"] == "pending"

    with SessionLocal() as session:
        links = list(
            session.scalars(
                select(DiscoveryRunCompany)
                .where(DiscoveryRunCompany.run_id == run_id)
                .order_by(DiscoveryRunCompany.id.asc())
            ).all()
        )
    assert [link.enrichment_status for link in links] == [
        "source_ingested",
        "website_enriched",
        "source_ingested",
        "source_ingested",
        "website_skipped_no_website",
        "website_needs_review",
    ]
    assert links[0].enrichment_error is None
    assert links[2].enrichment_error is None
    assert links[4].enrichment_error == "Company has no official website to scan."
    assert links[5].enrichment_error == "Needs manual review"

    original = registry.get("fixture")
    assert original is not None

    class NoopFixtureAdapter(FixtureAdapter):
        def discover(self, request: DiscoveryRequest) -> AdapterResult:
            return AdapterResult(records=[])

    registry.register(NoopFixtureAdapter(), replace=True)
    try:
        result = execute_run(run_id)
    finally:
        registry.register(original, replace=True)

    assert result.status == "completed"
    with SessionLocal() as session:
        run_row = session.get(DiscoveryRun, run_id)
        assert run_row is not None
        assert run_row.status == "completed"
        progress = run_row.progress
        links = list(
            session.scalars(
                select(DiscoveryRunCompany)
                .where(DiscoveryRunCompany.run_id == run_id)
                .order_by(DiscoveryRunCompany.id.asc())
            ).all()
        )
    assert progress["enrichment_enabled"] is True
    assert progress["enrichment_total"] == 3
    assert progress["enrichment_processed"] == 3
    assert progress["enrichment_completed"] == 0
    assert progress["enrichment_failed"] == 0
    assert progress["enrichment_skipped"] == 3
    assert "Website enrichment: 0 enriched, 0 need review, 0 failed, 3 skipped." in (
        progress["message"]
    )
    assert [link.enrichment_status for link in links] == [
        "website_skipped_no_website",
        "website_enriched",
        "website_skipped_no_website",
        "website_skipped_no_website",
        "website_skipped_no_website",
        "website_needs_review",
    ]
    assert links[1].enrichment_error is None
    assert links[4].enrichment_error == "Company has no official website to scan."
    assert links[5].enrichment_error == "Needs manual review"
    assert all(
        "no official website" in (links[index].enrichment_error or "").lower()
        for index in (0, 2, 3)
    )
    assert _job_count() == 0
