"""API tests for companies, contacts, filters, map and duplicate review."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import DuplicateCandidate

TECH_PAYLOAD = {
    "name": "Novi Sad Tech DOO",
    "description": "Software development and IT consulting company",
    "website": "www.novitech.rs",
    "address": "Bulevar Oslobođenja 12, Novi Sad",
    "latitude": 45.2551,
    "longitude": 19.8452,
    "emails": ["Office@NoviTech.rs"],
    "phones": ["+381 64 123 4567"],
}


def _create(client, **overrides):
    payload = {**TECH_PAYLOAD, **overrides}
    response = client.post("/api/companies", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_create_and_get_company(client):
    data = _create(client)

    assert data["name"] == "Novi Sad Tech DOO"
    assert data["normalized_name"] == "novi sad tech"
    assert data["category"] == "it"
    assert data["category_label"] == "IT"
    assert data["confidence_label"] == "high"
    assert data["classification_confidence"] >= 0.75
    assert data["classification_source"] == "rules"
    assert data["classification_signals"]
    assert data["description"] == "Software development and IT consulting company"
    assert data["website"] == "https://novitech.rs"
    assert data["website_domain"] == "novitech.rs"
    assert data["address"] == "Bulevar Oslobođenja 12, Novi Sad"
    assert data["city"] == "Novi Sad"
    assert data["latitude"] == pytest.approx(45.2551)
    assert data["longitude"] == pytest.approx(19.8452)
    assert data["location_accuracy"] == "exact"
    assert data["location_source"] == "manual"
    assert data["verification_status"] == "unverified"
    assert data["discovery_status"] == "manual"
    assert data["needs_review"] is False
    assert data["review_reason"] is None
    assert data["merged_into_id"] is None
    assert "website" in data["manual_fields"]
    assert "category" not in data["manual_fields"]

    assert data["primary_email"] == "office@novitech.rs"
    assert data["primary_phone"] == "+381641234567"
    assert data["email_count"] == 1
    assert data["phone_count"] == 1
    assert data["has_email"] is True
    assert data["has_phone"] is True
    assert data["has_website"] is True
    assert data["source_count"] == 1

    assert 70 <= data["data_quality_score"] <= 82
    breakdown = data["data_quality_breakdown"]
    assert breakdown["total"] == data["data_quality_score"]
    assert len(breakdown["components"]) == 9
    assert "not proof" in breakdown["note"]
    assert sum(c["max"] for c in breakdown["components"]) == 100

    contacts = {c["contact_type"]: c for c in data["contacts"]}
    assert contacts["email"]["value"] == "office@novitech.rs"
    assert contacts["email"]["is_primary"] is True
    assert contacts["email"]["verification_status"] == "unverified"
    assert contacts["email"]["source_name"] == "Manual entry"
    assert contacts["phone"]["value"] == "+381641234567"
    assert contacts["phone"]["is_primary"] is True
    assert len(data["contacts"]) == 2

    assert len(data["sources"]) == 1
    source_link = data["sources"][0]
    assert source_link["source_name"] == "Manual entry"
    assert source_link["source_type"] == "manual"
    assert source_link["source_url"] == "https://novitech.rs"

    history = data["verification_history"]
    assert len(history) == 1
    assert history[0]["field_name"] == "created"
    assert history[0]["new_value"] == "Novi Sad Tech DOO"

    company_id = data["id"]
    detail = client.get(f"/api/companies/{company_id}")
    assert detail.status_code == 200
    assert detail.json()["id"] == company_id
    assert detail.json()["name"] == data["name"]

    listing = client.get("/api/companies")
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 1
    assert body["page"] == 1
    assert body["page_size"] == 25
    assert body["pages"] == 1
    item = body["items"][0]
    assert item["id"] == company_id
    assert item["primary_email"] == "office@novitech.rs"
    assert "contacts" not in item


def test_create_validation_and_error_shapes(client):
    response = client.post("/api/companies", json={})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert isinstance(error["details"], list)

    for payload, fragment in [
        ({"name": "   "}, "name"),
        ({"name": "Firma", "emails": ["not-an-email"]}, "Invalid email"),
        ({"name": "Firma", "phones": ["abc"]}, "Invalid phone"),
        ({"name": "Firma", "website": "not a website"}, "Website must be"),
        ({"name": "Firma", "latitude": 45.25}, "Both latitude and longitude"),
        ({"name": "Firma", "category": "retail"}, "category"),
    ]:
        bad = client.post("/api/companies", json=payload)
        assert bad.status_code == 422, (payload, bad.text)
        body = bad.json()["error"]
        assert body["code"] == "validation_error"
        assert fragment.lower() in (body["message"] + str(body.get("details", ""))).lower()

    missing = client.get("/api/companies/999999")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    assert client.patch("/api/companies/999999", json={"name": "X"}).status_code == 404
    assert client.delete("/api/companies/999999").status_code == 404
    assert client.get("/api/companies/999999/contacts").status_code == 404

    for url in [
        "/api/companies?category=bogus",
        "/api/companies?verification_status=bogus",
        "/api/companies?sort_by=bogus",
        "/api/companies?min_quality=80&max_quality=20",
        "/api/companies?page=0",
        "/api/companies?page_size=0",
        "/api/companies?discovered_from=2030-01-01T00:00:00Z&discovered_to=2020-01-01T00:00:00Z",
    ]:
        bad = client.get(url)
        assert bad.status_code == 422, url
        assert bad.json()["error"]["code"] == "validation_error"

    duplicate = _create(client)
    conflict = client.post(
        "/api/companies",
        json={"name": "Some Other Name", "website": "https://novitech.rs"},
    )
    assert conflict.status_code == 409
    error = conflict.json()["error"]
    assert error["code"] == "conflict"
    assert error["details"]["matches"][0]["company_id"] == duplicate["id"]


def test_manual_category_update_history_and_location(client):
    created = client.post(
        "/api/companies",
        json={"name": "Rohat Firma", "category": "logistics", "phones": ["021 555 123"]},
    )
    assert created.status_code == 201
    company = created.json()
    company_id = company["id"]
    assert company["category"] == "logistics"
    assert company["classification_source"] == "manual"
    assert company["classification_confidence"] == 1.0
    assert "category" in company["manual_fields"]
    assert company["contacts"][0]["value"] == "+38121555123"

    patched = client.patch(
        f"/api/companies/{company_id}",
        json={
            "name": "Rohat Logistika DOO",
            "description": "Međunarodni transport i skladištenje",
            "website": "www.rohat.rs",
            "address": "Futoška 5, Novi Sad",
            "category": "it",
            "registration_number": "123-45678",
            "tax_number": "101234567",
            "needs_review": False,
        },
    )
    assert patched.status_code == 200, patched.text
    data = patched.json()
    assert data["name"] == "Rohat Logistika DOO"
    assert data["normalized_name"] == "rohat logistika"
    assert data["website"] == "https://rohat.rs"
    assert data["website_domain"] == "rohat.rs"
    assert data["category"] == "it"
    assert data["classification_source"] == "manual"
    assert data["registration_number"] == "12345678"
    assert data["tax_number"] == "101234567"
    for field in ("name", "description", "website", "address", "category", "registration_number", "tax_number"):
        assert field in data["manual_fields"]
    history_fields = {entry["field_name"] for entry in data["verification_history"]}
    assert {"name", "description", "website", "address", "category", "registration_number", "tax_number"} <= history_fields
    history_count = len(data["verification_history"])

    # Re-sending the same values does not create duplicate audit entries.
    same = client.patch(
        f"/api/companies/{company_id}",
        json={
            "name": "Rohat Logistika DOO",
            "description": "Međunarodni transport i skladištenje",
            "website": "https://rohat.rs",
            "address": "Futoška 5, Novi Sad",
        },
    )
    assert same.status_code == 200
    assert len(same.json()["verification_history"]) == history_count

    # Coordinates must be supplied as a pair.
    only_lat = client.patch(f"/api/companies/{company_id}", json={"latitude": 45.26})
    assert only_lat.status_code == 422
    assert only_lat.json()["error"]["code"] == "validation_error"

    with_coords = client.patch(
        f"/api/companies/{company_id}", json={"latitude": 45.26, "longitude": 19.85}
    )
    assert with_coords.status_code == 200
    loc = with_coords.json()
    assert loc["latitude"] == pytest.approx(45.26)
    assert loc["longitude"] == pytest.approx(19.85)
    assert loc["location_accuracy"] == "exact"
    assert loc["location_source"] == "manual"
    assert "latitude" in loc["manual_fields"]
    assert any(entry["field_name"] == "location" for entry in loc["verification_history"])

    accuracy = client.patch(
        f"/api/companies/{company_id}", json={"location_accuracy": "approximate"}
    )
    assert accuracy.status_code == 200
    assert accuracy.json()["location_accuracy"] == "approximate"
    assert any(
        entry["field_name"] == "location_accuracy"
        for entry in accuracy.json()["verification_history"]
    )

    cleared = client.patch(
        f"/api/companies/{company_id}", json={"latitude": None, "longitude": None}
    )
    assert cleared.status_code == 200
    cleared_data = cleared.json()
    assert cleared_data["latitude"] is None
    assert cleared_data["longitude"] is None
    assert cleared_data["location_accuracy"] == "unknown"
    assert cleared_data["location_source"] is None

    no_coords_accuracy = client.patch(
        f"/api/companies/{company_id}", json={"location_accuracy": "exact"}
    )
    assert no_coords_accuracy.status_code == 422

    bad_website = client.patch(f"/api/companies/{company_id}", json={"website": "ftp://bad"})
    assert bad_website.status_code == 422
    cleared_website = client.patch(f"/api/companies/{company_id}", json={"website": None})
    assert cleared_website.status_code == 200
    assert cleared_website.json()["website"] is None
    assert cleared_website.json()["website_domain"] is None


def test_verify_and_contact_management(client):
    company = _create(
        client,
        emails=["office@novitech.rs", "sales@novitech.rs"],
    )
    company_id = company["id"]
    assert company["primary_email"] == "office@novitech.rs"
    sales = next(c for c in company["contacts"] if c["value"] == "sales@novitech.rs")
    assert sales["is_primary"] is False
    quality_initial = company["data_quality_score"]

    verified = client.post(
        f"/api/companies/{company_id}/verify",
        json={"verification_status": "verified", "note": "Checked registry and website"},
    )
    assert verified.status_code == 200, verified.text
    verified_data = verified.json()
    assert verified_data["verification_status"] == "verified"
    assert verified_data["last_verified_at"] is not None
    assert verified_data["needs_review"] is False
    newest = verified_data["verification_history"][0]
    assert newest["field_name"] == "verification_status"
    assert newest["old_value"] == "unverified"
    assert newest["new_value"] == "verified"
    assert newest["verification_source"] == "manual_review"
    assert newest["note"] == "Checked registry and website"
    assert verified_data["data_quality_score"] == quality_initial

    review = client.post(
        f"/api/companies/{company_id}/verify",
        json={"verification_status": "needs_review", "note": "Need to recheck address"},
    )
    assert review.status_code == 200
    assert review.json()["needs_review"] is True
    assert review.json()["review_reason"] == "Need to recheck address"

    verified_again = client.post(
        f"/api/companies/{company_id}/verify",
        json={"verification_status": "verified"},
    )
    assert verified_again.json()["needs_review"] is False
    assert verified_again.json()["review_reason"] is None

    bad_verify = client.post(
        f"/api/companies/{company_id}/verify", json={"verification_status": "bogus"}
    )
    assert bad_verify.status_code == 422

    # Add contacts ---------------------------------------------------------
    added = client.post(
        f"/api/companies/{company_id}/contacts",
        json={
            "contact_type": "email",
            "value": "support@novitech.rs",
            "verification_status": "discovered",
        },
    )
    assert added.status_code == 201, added.text
    added_contact = added.json()
    assert added_contact["value"] == "support@novitech.rs"
    assert added_contact["normalized_value"] == "support@novitech.rs"
    assert added_contact["is_primary"] is False
    assert added_contact["verification_status"] == "discovered"
    assert added_contact["source_name"] == "Manual entry"

    duplicate = client.post(
        f"/api/companies/{company_id}/contacts",
        json={"contact_type": "email", "value": "SUPPORT@novitech.rs"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "conflict"
    assert duplicate.json()["error"]["details"]["contact_id"] == added_contact["id"]

    invalid_email = client.post(
        f"/api/companies/{company_id}/contacts",
        json={"contact_type": "email", "value": "broken"},
    )
    assert invalid_email.status_code == 422
    assert invalid_email.json()["error"]["code"] == "validation_error"

    bad_type = client.post(
        f"/api/companies/{company_id}/contacts",
        json={"contact_type": "fax", "value": "123"},
    )
    assert bad_type.status_code == 422

    phone = client.post(
        f"/api/companies/{company_id}/contacts",
        json={"contact_type": "phone", "value": "063 555 000"},
    )
    assert phone.status_code == 201
    phone_contact = phone.json()
    assert phone_contact["value"] == "+38163555000"
    assert phone_contact["is_primary"] is False

    make_primary = client.patch(
        f"/api/contacts/{phone_contact['id']}", json={"is_primary": True}
    )
    assert make_primary.status_code == 200
    assert make_primary.json()["is_primary"] is True
    detail_after = client.get(f"/api/companies/{company_id}").json()
    phones = [c for c in detail_after["contacts"] if c["contact_type"] == "phone"]
    assert sum(1 for c in phones if c["is_primary"]) == 1
    assert next(c for c in phones if c["id"] == phone_contact["id"])["is_primary"] is True

    verify_contact = client.patch(
        f"/api/contacts/{added_contact['id']}", json={"verification_status": "verified"}
    )
    assert verify_contact.status_code == 200
    assert verify_contact.json()["verification_status"] == "verified"
    assert verify_contact.json()["last_verified_at"] is not None
    detail_after = client.get(f"/api/companies/{company_id}").json()
    assert detail_after["data_quality_score"] > quality_initial + 9

    collision = client.patch(
        f"/api/contacts/{added_contact['id']}", json={"value": "office@novitech.rs"}
    )
    assert collision.status_code == 409

    invalid_update = client.patch(
        f"/api/contacts/{added_contact['id']}", json={"value": "still-broken"}
    )
    assert invalid_update.status_code == 422

    office = next(c for c in detail_after["contacts"] if c["value"] == "office@novitech.rs")
    deleted = client.delete(f"/api/contacts/{office['id']}")
    assert deleted.status_code == 204
    after_delete = client.get(f"/api/companies/{company_id}").json()
    remaining_emails = [c for c in after_delete["contacts"] if c["contact_type"] == "email"]
    assert {c["value"] for c in remaining_emails} == {"sales@novitech.rs", "support@novitech.rs"}
    assert sum(1 for c in remaining_emails if c["is_primary"]) == 1
    assert next(c for c in remaining_emails if c["value"] == "sales@novitech.rs")["is_primary"] is True

    assert client.delete(f"/api/contacts/{office['id']}").status_code == 404
    assert client.patch("/api/contacts/999999", json={"is_primary": True}).status_code == 404


def test_duplicate_review_merge_and_dismiss(client):
    first = client.post("/api/companies", json={"name": "Delta Systems DOO"}).json()
    second = client.post("/api/companies", json={"name": "Delta Systems d.o.o."})
    assert second.status_code == 201
    second_data = second.json()
    assert second_data["needs_review"] is True
    assert "Delta Systems" in second_data["review_reason"]

    pending = client.get("/api/duplicates?status=pending").json()
    assert len(pending) == 1
    candidate = pending[0]
    assert candidate["company_id"] == min(first["id"], second_data["id"])
    assert candidate["candidate_company_id"] == max(first["id"], second_data["id"])
    assert {candidate["company_name"], candidate["candidate_company_name"]} == {
        "Delta Systems DOO",
        "Delta Systems d.o.o.",
    }
    assert candidate["score"] == pytest.approx(0.55)
    assert candidate["status"] == "pending"
    assert candidate["reasons"][0]["type"] == "name_exact"

    assert client.get(f"/api/duplicates/{candidate['id']}").json()["id"] == candidate["id"]

    merged = client.post(
        f"/api/duplicates/{candidate['id']}/merge", json={"note": "Confirmed same company"}
    )
    assert merged.status_code == 200, merged.text
    merged_data = merged.json()
    assert merged_data["id"] == candidate["company_id"]
    assert any(
        entry["field_name"] == "duplicate_note" and entry["new_value"] == "Confirmed same company"
        for entry in merged_data["verification_history"]
    )
    archived = client.get(f"/api/companies/{candidate['candidate_company_id']}").json()
    assert archived["merged_into_id"] == candidate["company_id"]
    assert archived["discovery_status"] == "archived"

    # Merged companies are hidden from the directory.
    listing = client.get("/api/companies").json()
    assert listing["total"] == 1
    assert listing["items"][0]["id"] == candidate["company_id"]

    assert client.get("/api/duplicates?status=pending").json() == []
    resolved = client.get("/api/duplicates?status=merged").json()
    assert len(resolved) == 1 and resolved[0]["resolved_at"] is not None
    assert len(client.get("/api/duplicates?status=all").json()) == 1
    assert client.get("/api/duplicates?status=bogus").status_code == 422
    assert client.post(f"/api/duplicates/{candidate['id']}/merge").status_code == 409
    assert client.post(f"/api/duplicates/{candidate['id']}/dismiss").status_code == 409

    # Dismiss flow ---------------------------------------------------------
    third = client.post("/api/companies", json={"name": "Sigma Group"}).json()
    fourth = client.post("/api/companies", json={"name": "Sigma Group DOO"}).json()
    assert fourth["needs_review"] is True
    pending = client.get("/api/duplicates?status=pending").json()
    assert len(pending) == 1
    dismissed = client.post(
        f"/api/duplicates/{pending[0]['id']}/dismiss", json={"note": "Different firms"}
    )
    assert dismissed.status_code == 200
    assert dismissed.json()["status"] == "dismissed"
    assert dismissed.json()["resolved_at"] is not None
    assert client.get(f"/api/companies/{fourth['id']}").json()["needs_review"] is False
    assert client.get("/api/duplicates?status=pending").json() == []
    assert client.get(f"/api/companies/{third['id']}").json()["needs_review"] is False

    # Manual merge endpoint and protections --------------------------------
    left = client.post(
        "/api/companies", json={"name": "Zeta One", "phones": ["060 123 4567"]}
    ).json()
    right = client.post(
        "/api/companies", json={"name": "Omega Two", "phones": ["0601234567"]}
    ).json()
    assert right["needs_review"] is False

    manual = client.post(
        f"/api/companies/{left['id']}/merge", json={"duplicate_company_id": right["id"]}
    )
    assert manual.status_code == 200, manual.text
    assert manual.json()["id"] == left["id"]
    assert len(manual.json()["contacts"]) == 1
    assert client.get(f"/api/companies/{right['id']}").json()["merged_into_id"] == left["id"]

    again = client.post(
        f"/api/companies/{left['id']}/merge", json={"duplicate_company_id": right["id"]}
    )
    assert again.status_code == 409
    self_merge = client.post(
        f"/api/companies/{left['id']}/merge", json={"duplicate_company_id": left["id"]}
    )
    assert self_merge.status_code == 422
    assert client.delete(f"/api/companies/{left['id']}").status_code == 409
    assert client.patch(f"/api/companies/{right['id']}", json={"name": "Changed"}).status_code == 409
    assert client.post(
        f"/api/companies/{right['id']}/contacts",
        json={"contact_type": "email", "value": "x@example.rs"},
    ).status_code == 409

    with SessionLocal() as session:
        statuses = sorted(session.scalars(select(DuplicateCandidate.status)).all())
    assert statuses == ["dismissed", "merged"]


def test_filters_sort_pagination_and_map(client):
    alfa = client.post(
        "/api/companies",
        json={
            "name": "Alfa Softver",
            "description": "Razvoj softvera i informacionih tehnologija",
            "website": "https://alfasoft.rs",
            "address": "Bulevar Oslobođenja 12, Novi Sad",
            "latitude": 45.2551,
            "longitude": 19.8452,
            "category": "it",
            "emails": ["office@alfasoft.rs"],
            "phones": ["064 100 0001"],
        },
    ).json()
    dunav = client.post(
        "/api/companies",
        json={
            "name": "Dunav Transport",
            "description": "Transport robe i logistika",
            "website": "https://dunavtransport.rs",
            "address": "Futoška 5, Novi Sad",
            "latitude": 45.2480,
            "longitude": 19.8420,
            "category": "logistics",
            "phones": ["064 200 0002"],
        },
    ).json()
    pekara = client.post(
        "/api/companies",
        json={
            "name": "Gradska Pekara",
            "description": "Pekara i prodaja hleba",
            "address": "Novi Sad",
            "category": "other",
        },
    ).json()
    consulting = client.post(
        "/api/companies",
        json={"name": "Novi Sad Consulting", "emails": ["info@consulting.rs"]},
    ).json()
    assert consulting["category"] == "uncertain"
    assert consulting["manual_fields"] == []
    assert pekara["category"] == "other"

    client.post(
        f"/api/companies/{alfa['id']}/verify",
        json={"verification_status": "verified", "note": "Verified manually"},
    )

    def names(query: str = "") -> list[str]:
        response = client.get(f"/api/companies{query}")
        assert response.status_code == 200, (query, response.text)
        return [item["name"] for item in response.json()["items"]]

    assert len(names()) == 4
    assert names("?category=it") == ["Alfa Softver"]
    assert sorted(names("?category=it,logistics")) == ["Alfa Softver", "Dunav Transport"]
    assert sorted(names("?category=it&category=logistics")) == ["Alfa Softver", "Dunav Transport"]
    assert names("?category=other") == ["Gradska Pekara"]

    assert names("?q=softver") == ["Alfa Softver"]
    assert names("?q=alfasoft.rs") == ["Alfa Softver"]
    assert names("?q=office@alfasoft.rs") == ["Alfa Softver"]
    assert names("?q=pekara") == ["Gradska Pekara"]
    assert names("?q=TRANSPORT") == ["Dunav Transport"]
    assert names("?q=logistika") == ["Dunav Transport"]
    assert names("?q=nepostoji-nista") == []

    assert sorted(names("?has_email=true")) == ["Alfa Softver", "Novi Sad Consulting"]
    assert sorted(names("?has_email=false")) == ["Dunav Transport", "Gradska Pekara"]
    assert sorted(names("?has_phone=true")) == ["Alfa Softver", "Dunav Transport"]
    assert sorted(names("?has_website=true")) == ["Alfa Softver", "Dunav Transport"]
    assert sorted(names("?has_website=false")) == ["Gradska Pekara", "Novi Sad Consulting"]
    assert sorted(names("?has_location=true")) == ["Alfa Softver", "Dunav Transport"]
    assert sorted(names("?has_location=false")) == ["Gradska Pekara", "Novi Sad Consulting"]

    assert names("?verification_status=verified") == ["Alfa Softver"]
    assert names("?verification_status=verified,unverified&category=logistics") == ["Dunav Transport"]
    assert names("?needs_review=true") == []
    client.patch(
        f"/api/companies/{dunav['id']}",
        json={"needs_review": True, "review_reason": "Check address"},
    )
    assert names("?needs_review=true") == ["Dunav Transport"]
    assert len(names("?needs_review=false")) == 3

    assert sorted(names("?min_quality=60")) == ["Alfa Softver", "Dunav Transport"]
    assert sorted(names("?max_quality=35")) == ["Gradska Pekara", "Novi Sad Consulting"]
    assert sorted(names("?min_quality=25&max_quality=30")) == ["Novi Sad Consulting"]

    sources = client.get("/api/sources").json()
    manual_source = next(s for s in sources if s["name"] == "Manual entry")
    assert len(names(f"?source_id={manual_source['id']}")) == 4
    assert names("?source_id=99999") == []

    assert names("?sort_by=name&sort_order=asc") == [
        "Alfa Softver",
        "Dunav Transport",
        "Gradska Pekara",
        "Novi Sad Consulting",
    ]
    assert names("?sort_by=name&sort_order=desc") == [
        "Novi Sad Consulting",
        "Gradska Pekara",
        "Dunav Transport",
        "Alfa Softver",
    ]
    assert names()[0] == "Alfa Softver"

    page1 = client.get("/api/companies?page_size=2&page=1").json()
    assert page1["total"] == 4 and page1["pages"] == 2 and len(page1["items"]) == 2
    page2 = client.get("/api/companies?page_size=2&page=2").json()
    assert len(page2["items"]) == 2
    assert {i["id"] for i in page1["items"]}.isdisjoint({i["id"] for i in page2["items"]})
    page3 = client.get("/api/companies?page_size=2&page=3").json()
    assert page3["items"] == [] and page3["pages"] == 2
    clamped = client.get("/api/companies?page_size=500").json()
    assert clamped["page_size"] == 200

    assert names("?discovered_from=2030-01-01T00:00:00Z") == []
    assert len(names("?discovered_to=2030-01-01T00:00:00Z")) == 4

    # Map endpoint ---------------------------------------------------------
    map_all = client.get("/api/companies/map").json()
    assert map_all["total"] == 2
    assert map_all["truncated"] is False
    assert {p["name"] for p in map_all["items"]} == {"Alfa Softver", "Dunav Transport"}
    alfa_point = next(p for p in map_all["items"] if p["id"] == alfa["id"])
    assert alfa_point["latitude"] == pytest.approx(45.2551)
    assert alfa_point["primary_email"] == "office@alfasoft.rs"
    assert alfa_point["category"] == "it"

    map_logistics = client.get("/api/companies/map?category=logistics").json()
    assert [p["name"] for p in map_logistics["items"]] == ["Dunav Transport"]
    map_email = client.get("/api/companies/map?has_email=true").json()
    assert [p["name"] for p in map_email["items"]] == ["Alfa Softver"]

    map_bbox = client.get(
        "/api/companies/map?min_lat=45.252&max_lat=45.258&min_lon=19.843&max_lon=19.848"
    ).json()
    assert [p["name"] for p in map_bbox["items"]] == ["Alfa Softver"]
    assert map_bbox["total"] == 1

    partial_bbox = client.get("/api/companies/map?min_lat=45.252")
    assert partial_bbox.status_code == 422
    reversed_bbox = client.get(
        "/api/companies/map?min_lat=45.30&max_lat=45.20&min_lon=19.70&max_lon=19.90"
    )
    assert reversed_bbox.status_code == 422

    # District filter after a district is created for the point -------------
    from geoalchemy2.elements import WKTElement

    from app.models import District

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

    patched = client.patch(
        f"/api/companies/{alfa['id']}", json={"latitude": 45.2551, "longitude": 19.8452}
    )
    assert patched.status_code == 200
    assert patched.json()["district_id"] == district_id
    assert patched.json()["district_name"] == "Centar"
    assert names(f"?district_id={district_id}") == ["Alfa Softver"]
    point = next(
        p for p in client.get("/api/companies/map").json()["items"] if p["id"] == alfa["id"]
    )
    assert point["district_name"] == "Centar"
    assert names("?q=centar") == ["Alfa Softver"]


def test_delete_company(client):
    company = _create(client)
    response = client.delete(f"/api/companies/{company['id']}")
    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/api/companies/{company['id']}").status_code == 404
