"""API tests for Phase 7 dashboard analytics built from live records."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import (
    Company,
    Contact,
    DiscoveryRun,
    District,
    DuplicateCandidate,
)


def _create_company(client, payload: dict) -> dict:
    response = client.post("/api/companies", json={"allow_duplicate": True, **payload})
    assert response.status_code == 201, response.text
    return response.json()


def _update_company(company_id: int, **fields) -> None:
    with SessionLocal() as session:
        company = session.get(Company, company_id)
        assert company is not None
        for key, value in fields.items():
            setattr(company, key, value)
        session.commit()


def _contact_ids(company_id: int, contact_type: str) -> list[int]:
    with SessionLocal() as session:
        return list(
            session.scalars(
                select(Contact.id).where(
                    Contact.company_id == company_id,
                    Contact.contact_type == contact_type,
                )
            ).all()
        )


def test_dashboard_empty_workspace_and_query_validation(client):
    summary_response = client.get("/api/dashboard/summary")
    assert summary_response.status_code == 200
    summary = summary_response.json()
    assert summary["total_companies"] == 0
    assert summary["it_companies"] == 0
    assert summary["logistics_companies"] == 0
    assert summary["companies_with_email"] == 0
    assert summary["companies_with_phone"] == 0
    assert summary["companies_with_website"] == 0
    assert summary["verified_companies"] == 0
    assert summary["needs_review_companies"] == 0
    assert summary["mapped_companies"] == 0
    assert summary["high_quality_companies"] == 0
    assert summary["medium_quality_companies"] == 0
    assert summary["low_quality_companies"] == 0
    assert summary["unassigned_companies"] == 0
    assert summary["pending_duplicates"] == 0
    assert summary["active_discovery_runs"] == 0
    assert summary["import_batches_count"] == 0
    assert summary["sources_count"] >= 1
    assert summary["recent_companies"] == []
    assert summary["companies_by_district"] == []
    assert [item["category"] for item in summary["companies_by_category"]] == [
        "it",
        "logistics",
        "other",
        "uncertain",
    ]
    assert all(item["count"] == 0 for item in summary["companies_by_category"])
    completeness = {item["key"]: item for item in summary["contact_completeness"]}
    assert list(completeness) == [
        "email",
        "phone",
        "website",
        "address",
        "location",
        "any_contact",
        "email_and_phone",
    ]
    assert all(item["count"] == 0 and item["percentage"] == 0.0 for item in completeness.values())

    history_response = client.get("/api/dashboard/discovery-history")
    assert history_response.status_code == 200
    history = history_response.json()
    assert history["window_days"] == 30
    assert history["timeline"] == []
    assert history["recent_runs"] == []
    assert history["totals"]["runs"] == 0
    assert history["totals"]["discovered"] == 0

    for params in (
        {"days": 0},
        {"days": 366},
        {"limit": 0},
        {"limit": 51},
        {"days": "abc"},
    ):
        bad = client.get("/api/dashboard/discovery-history", params=params)
        assert bad.status_code == 422, params
        assert bad.json()["error"]["code"] == "validation_error"


def test_dashboard_summary_counts_active_records_and_breakdowns(client):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    a = _create_company(
        client,
        {
            "name": "Alfa Softver DOO",
            "category": "it",
            "website": "https://alfasoft.example.rs",
            "address": "Bulevar Oslobođenja 12, Novi Sad",
            "latitude": 45.2551,
            "longitude": 19.8452,
            "emails": ["office@alfasoft.example.rs"],
            "phones": ["+381 21 123 456"],
        },
    )
    b = _create_company(
        client,
        {
            "name": "Dunav Logistika DOO",
            "category": "logistics",
            "address": "Futoška 5, Novi Sad",
            "emails": ["office@dunavlogistics.example.rs"],
            "phones": ["+381 64 111 222"],
            "contacts": [
                {
                    "contact_type": "website",
                    "value": "https://dunavlogistics.example.rs",
                    "is_primary": False,
                }
            ],
        },
    )
    c = _create_company(
        client,
        {
            "name": "Treća Firma",
            "category": "other",
            "emails": ["invalid@third.example.rs"],
            "phones": ["+381 64 333 444"],
        },
    )
    d = _create_company(
        client,
        {
            "name": "Četvrta Tehnika",
            "category": "uncertain",
            "emails": ["office@cetvrta.example.rs"],
            "phones": ["+381 64 555 666"],
            "latitude": 45.2601,
            "longitude": 19.8502,
        },
    )
    merged = _create_company(
        client,
        {
            "name": "Spojena Firma DOO",
            "category": "it",
            "website": "https://merged.example.rs",
            "address": "Bulevar Oslobođenja 99, Novi Sad",
            "latitude": 45.27,
            "longitude": 19.86,
            "emails": ["office@merged.example.rs"],
            "phones": ["+381 64 777 888"],
        },
    )

    with SessionLocal() as session:
        centar = District(name="Centar", city="Novi Sad")
        podbara = District(name="Podbara", city="Novi Sad")
        session.add_all([centar, podbara])
        session.flush()
        centar_id, podbara_id = centar.id, podbara.id
        session.commit()

    _update_company(
        a["id"],
        district_id=centar_id,
        data_quality_score=80.0,
        verification_status="verified",
        updated_at=now - timedelta(hours=1),
    )
    _update_company(
        b["id"],
        district_id=centar_id,
        data_quality_score=60.0,
        verification_status="unverified",
        needs_review=True,
        review_reason="Missing coordinates",
        updated_at=now - timedelta(hours=2),
    )
    _update_company(
        c["id"],
        district_id=None,
        data_quality_score=30.0,
        verification_status="unverified",
        updated_at=now - timedelta(hours=4),
    )
    _update_company(
        d["id"],
        district_id=podbara_id,
        data_quality_score=90.0,
        verification_status="verified",
        updated_at=now - timedelta(minutes=30),
    )
    _update_company(
        merged["id"],
        district_id=centar_id,
        data_quality_score=99.0,
        verification_status="verified",
        merged_into_id=a["id"],
        updated_at=now,
    )

    # Invalid contacts (both email and phone) must not count as available contact info.
    with SessionLocal() as session:
        for contact_id in _contact_ids(c["id"], "email") + _contact_ids(c["id"], "phone"):
            contact = session.get(Contact, contact_id)
            assert contact is not None
            contact.verification_status = "invalid"
        session.commit()

    # A pending duplicate counts; resolved duplicates do not. Both records stay active.
    with SessionLocal() as session:
        session.add_all(
            [
                DuplicateCandidate(
                    company_id=a["id"],
                    candidate_company_id=c["id"],
                    score=0.7,
                    reasons=[{"type": "name", "weight": 0.7, "detail": "Test"}],
                    status="pending",
                ),
                DuplicateCandidate(
                    company_id=b["id"],
                    candidate_company_id=c["id"],
                    score=0.5,
                    reasons=[{"type": "name", "weight": 0.5, "detail": "Test"}],
                    status="dismissed",
                ),
                DiscoveryRun(
                    run_name="Pending run",
                    selected_categories=["it"],
                    selected_sources=["fixture"],
                    status="pending",
                ),
                DiscoveryRun(
                    run_name="Running run",
                    selected_categories=["it"],
                    selected_sources=["fixture"],
                    status="running",
                ),
                DiscoveryRun(
                    run_name="Completed run",
                    selected_categories=["it"],
                    selected_sources=["fixture"],
                    status="completed",
                ),
            ]
        )
        session.commit()

    preview = client.post(
        "/api/imports/preview",
        files={"file": ("empty.csv", b"name\nZeta DOO\n", "text/plain")},
    )
    assert preview.status_code == 201, preview.text

    response = client.get("/api/dashboard/summary")
    assert response.status_code == 200
    data = response.json()

    assert data["total_companies"] == 4
    assert data["it_companies"] == 1
    assert data["logistics_companies"] == 1
    assert data["companies_with_email"] == 3
    assert data["companies_with_phone"] == 3
    assert data["companies_with_website"] == 2
    assert data["verified_companies"] == 2
    assert data["needs_review_companies"] == 1
    assert data["mapped_companies"] == 2
    assert data["high_quality_companies"] == 2
    assert data["medium_quality_companies"] == 1
    assert data["low_quality_companies"] == 1
    assert data["unassigned_companies"] == 1
    assert data["pending_duplicates"] == 1
    assert data["active_discovery_runs"] == 2
    assert data["import_batches_count"] == 1
    assert data["sources_count"] >= 1

    categories = {item["category"]: item for item in data["companies_by_category"]}
    assert categories["it"]["count"] == 1
    assert categories["it"]["label"] == "IT"
    assert categories["logistics"]["count"] == 1
    assert categories["logistics"]["label"] == "Transportation & Logistics"
    assert categories["other"]["count"] == 1
    assert categories["uncertain"]["count"] == 1

    districts = data["companies_by_district"]
    assert [(item["name"], item["count"]) for item in districts] == [
        ("Centar", 2),
        ("Podbara", 1),
    ]
    assert districts[0]["district_id"] == centar_id

    completeness = {item["key"]: item for item in data["contact_completeness"]}
    assert completeness["email"]["count"] == 3
    assert completeness["email"]["total"] == 4
    assert completeness["email"]["percentage"] == 75.0
    assert completeness["phone"]["count"] == 3
    assert completeness["phone"]["percentage"] == 75.0
    assert completeness["website"]["count"] == 2
    assert completeness["website"]["percentage"] == 50.0
    assert completeness["address"]["count"] == 2
    assert completeness["address"]["percentage"] == 50.0
    assert completeness["location"]["count"] == 2
    assert completeness["location"]["percentage"] == 50.0
    assert completeness["any_contact"]["count"] == 3
    assert completeness["any_contact"]["percentage"] == 75.0
    assert completeness["email_and_phone"]["count"] == 3
    assert completeness["email_and_phone"]["percentage"] == 75.0

    recent = data["recent_companies"]
    assert [item["id"] for item in recent] == [d["id"], a["id"], b["id"], c["id"]]
    assert all(item["merged_into_id"] is None for item in recent)
    assert merged["id"] not in {item["id"] for item in recent}


def test_dashboard_discovery_history_window_timeline_and_recent_runs(client):
    now = datetime.now(timezone.utc).replace(microsecond=0)

    def run(
        name: str,
        *,
        created_at: datetime,
        status: str,
        discovered: int = 0,
        new: int = 0,
        updated: int = 0,
        duplicates: int = 0,
        ignored: int = 0,
        failed: int = 0,
        error_summary: str | None = None,
    ) -> DiscoveryRun:
        return DiscoveryRun(
            run_name=name,
            target_city="Novi Sad",
            selected_categories=["it", "logistics"],
            selected_sources=["osm"],
            options={},
            status=status,
            discovered_count=discovered,
            new_company_count=new,
            updated_company_count=updated,
            duplicate_count=duplicates,
            ignored_count=ignored,
            failed_count=failed,
            error_summary=error_summary,
            created_at=created_at,
            updated_at=created_at,
        )

    old_day = (now - timedelta(days=40)).date()
    day_one = (now - timedelta(days=3)).date()
    day_two = (now - timedelta(days=1)).date()
    today = now.date()

    with SessionLocal() as session:
        session.add_all(
            [
                run(
                    "Old run outside window",
                    created_at=now - timedelta(days=40),
                    status="completed",
                    discovered=99,
                    new=99,
                ),
                run(
                    "Completed run",
                    created_at=now - timedelta(days=3),
                    status="completed",
                    discovered=10,
                    new=4,
                    updated=2,
                    duplicates=3,
                    ignored=1,
                ),
                run(
                    "Failed run",
                    created_at=now - timedelta(days=3) + timedelta(hours=1),
                    status="failed",
                    failed=1,
                    error_summary="OSM endpoint timed out",
                ),
                run(
                    "Completed with errors",
                    created_at=now - timedelta(days=1),
                    status="completed_with_errors",
                    discovered=4,
                    new=2,
                    failed=1,
                ),
                run(
                    "Running run",
                    created_at=now - timedelta(hours=2),
                    status="running",
                    discovered=5,
                    new=1,
                    updated=1,
                ),
                run(
                    "Pending run",
                    created_at=now - timedelta(hours=1),
                    status="pending",
                ),
            ]
        )
        session.commit()

    response = client.get("/api/dashboard/discovery-history")
    assert response.status_code == 200
    data = response.json()

    assert data["window_days"] == 30
    assert data["totals"] == {
        "runs": 5,
        "completed": 1,
        "completed_with_errors": 1,
        "failed": 1,
        "cancelled": 0,
        "active": 2,
        "discovered": 19,
        "new_companies": 7,
        "updated_companies": 3,
        "duplicates": 3,
        "ignored": 1,
        "failed_items": 2,
    }

    timeline = data["timeline"]
    assert [point["date"] for point in timeline] == [
        day_one.isoformat(),
        day_two.isoformat(),
        today.isoformat(),
    ]
    assert timeline[0]["runs"] == 2
    assert timeline[0]["completed"] == 1
    assert timeline[0]["failed"] == 1
    assert timeline[0]["discovered"] == 10
    assert timeline[1]["runs"] == 1
    assert timeline[1]["completed_with_errors"] == 1
    assert timeline[2]["runs"] == 2
    assert timeline[2]["active"] == 2
    assert timeline[2]["discovered"] == 5
    assert old_day.isoformat() not in [point["date"] for point in timeline]

    recent = data["recent_runs"]
    assert [item["run_name"] for item in recent] == [
        "Pending run",
        "Running run",
        "Completed with errors",
        "Failed run",
        "Completed run",
    ]
    failed = next(item for item in recent if item["run_name"] == "Failed run")
    assert failed["status"] == "failed"
    assert failed["failed_count"] == 1
    assert failed["error_summary"] == "OSM endpoint timed out"
    assert failed["selected_sources"] == ["osm"]
    assert failed["selected_categories"] == ["it", "logistics"]

    limited = client.get("/api/dashboard/discovery-history", params={"days": 30, "limit": 2})
    assert limited.status_code == 200
    limited_data = limited.json()
    assert [item["run_name"] for item in limited_data["recent_runs"]] == [
        "Pending run",
        "Running run",
    ]
    assert limited_data["totals"]["runs"] == 5

    wider = client.get("/api/dashboard/discovery-history", params={"days": 60})
    assert wider.status_code == 200
    wider_data = wider.json()
    assert wider_data["totals"]["runs"] == 6
    assert wider_data["totals"]["discovered"] == 118
    assert wider_data["recent_runs"][-1]["run_name"] == "Old run outside window"
    assert wider_data["timeline"][0]["date"] == old_day.isoformat()
