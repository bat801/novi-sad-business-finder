"""API tests for CSV/JSON/XLSX import previews, commits and error reports."""

from __future__ import annotations

import io
import json
from typing import Any

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import DuplicateCandidate

LEGACY_HEADER = (
    "name,category,address,lat,lng,website,email,phone,linkedin,facebook,"
    "description,sourceUrl"
)


def _preview(
    client,
    content: str | bytes,
    *,
    filename: str = "companies.csv",
    mapping: str | dict[str, Any] | None = None,
    mode: str | None = None,
    content_type: str = "text/plain",
):
    payload = content.encode("utf-8") if isinstance(content, str) else content
    data: dict[str, Any] = {}
    if mapping is not None:
        data["mapping"] = mapping if isinstance(mapping, str) else json.dumps(mapping)
    if mode is not None:
        data["mode"] = mode
    return client.post(
        "/api/imports/preview",
        files={"file": (filename, payload, content_type)},
        data=data or None,
    )


def _preview_ok(client, content: str | bytes, **kwargs) -> dict[str, Any]:
    response = _preview(client, content, **kwargs)
    assert response.status_code == 201, response.text
    return response.json()


def _commit(client, batch_id: int) -> dict[str, Any]:
    response = client.post(f"/api/imports/{batch_id}/commit")
    assert response.status_code == 200, response.text
    return response.json()


def _companies(client) -> list[dict[str, Any]]:
    response = client.get("/api/companies", params={"page_size": 100})
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _legacy_csv() -> str:
    return "\n".join(
        [
            LEGACY_HEADER,
            (
                'Tech Novi DOO,IT,"Bulevar Oslobodjenja 1, Novi Sad",45.2551,19.8452,'
                "https://technovi.rs,office@technovi.rs,+381 21 123 456,"
                "https://linkedin.com/company/technovi,https://facebook.com/technovi,"
                "Software development and IT consulting company,https://directory.example/technovi"
            ),
            'Logistika Dunav DOO,logistics,"Futoski put 10, Novi Sad",,,,,,,,Freight transport,',
            "   ,IT,,,,,,,,,,",
        ]
    )


def test_legacy_csv_preview_commit_contacts_quality_and_history(client):
    content = _legacy_csv()
    detail = _preview_ok(client, content, filename="legacy.csv")

    assert detail["status"] == "previewed"
    assert detail["format"] == "csv"
    assert detail["mode"] == "create_or_merge"
    mapping = detail["mapping"]
    assert mapping["name"] == "name"
    assert mapping["category"] == "category"
    assert mapping["latitude"] == "lat"
    assert mapping["longitude"] == "lng"
    assert mapping["source_url"] == "sourceUrl"
    assert mapping["linkedin"] == "linkedin"
    assert mapping["facebook"] == "facebook"
    assert detail["preview"]["required_fields_unmapped"] == []
    assert detail["preview"]["unmapped_columns"] == []

    preview = detail["preview"]
    summary = preview["summary"]
    assert summary["total_rows"] == 3
    assert summary["create_count"] == 2
    assert summary["invalid_count"] == 1
    assert summary["update_count"] == 0
    assert summary["skip_count"] == 0
    assert summary["failed_count"] == 0
    assert preview["rows"][0]["action"] == "create"
    assert preview["rows"][0]["category"] == "it"
    assert preview["rows"][1]["action"] == "create"
    assert set(preview["rows"][1]["missing_fields"]) == {
        "website",
        "email",
        "phone",
        "coordinates",
    }
    assert preview["rows"][2]["action"] == "invalid"
    assert preview["rows"][2]["errors"][0]["field"] == "name"
    assert summary["missing_fields"]["website"] >= 1
    assert summary["missing_fields"]["email"] >= 1
    assert summary["missing_fields"]["phone"] >= 1
    assert summary["missing_fields"]["coordinates"] == 2

    # Preview must not modify companies.
    assert _companies(client) == []

    committed = _commit(client, detail["id"])
    assert committed["status"] == "committed"
    assert committed["committed_at"] is not None
    result = committed["result"]
    assert result["summary"]["create_count"] == 2
    assert result["summary"]["invalid_count"] == 1
    assert len(result["created_company_ids"]) == 2
    assert result["rows"][0]["company_id"] is not None
    assert result["rows"][2]["action"] == "invalid"

    companies = _companies(client)
    assert len(companies) == 2
    tech_item = next(item for item in companies if item["name"] == "Tech Novi DOO")
    tech = client.get(f"/api/companies/{tech_item['id']}").json()

    assert tech["category"] == "it"
    assert tech["classification_source"] == "provided"
    assert tech["classification_confidence"] == 1.0
    assert tech["verification_status"] == "discovered"
    assert tech["discovery_status"] == "discovered"
    assert tech["website"] == "https://technovi.rs"
    assert tech["address"] == "Bulevar Oslobodjenja 1, Novi Sad"
    assert tech["latitude"] == pytest.approx(45.2551)
    assert tech["longitude"] == pytest.approx(19.8452)
    assert tech["location_accuracy"] == "approximate"
    assert tech["location_source"] == "import"
    assert tech["description"] == "Software development and IT consulting company"
    assert tech["manual_fields"] == []
    assert tech["needs_review"] is False
    assert tech["data_quality_score"] > 50

    contact_types = {contact["contact_type"] for contact in tech["contacts"]}
    assert contact_types == {"email", "phone", "linkedin", "facebook"}
    email = next(c for c in tech["contacts"] if c["contact_type"] == "email")
    assert email["value"] == "office@technovi.rs"
    assert email["is_primary"] is True
    assert email["verification_status"] == "discovered"
    assert email["source_name"] == "CSV/JSON import"
    phone = next(c for c in tech["contacts"] if c["contact_type"] == "phone")
    assert phone["normalized_value"] == "+38121123456"

    assert len(tech["sources"]) == 1
    source_link = tech["sources"][0]
    assert source_link["source_name"] == "CSV/JSON import"
    assert source_link["source_type"] == "import"
    assert source_link["source_url"] == "https://directory.example/technovi"
    assert source_link["source_record_id"].startswith("import:")
    assert source_link["source_record_id"].endswith(":row:1")

    history_fields = {entry["field_name"] for entry in tech["verification_history"]}
    assert "created" in history_fields

    report = client.get(f"/api/imports/{detail['id']}/errors")
    assert report.status_code == 200, report.text
    report_data = report.json()
    assert report_data["item_count"] == 1
    assert report_data["items"][0]["row_number"] == 3
    assert report_data["items"][0]["action"] == "invalid"
    assert report_data["items"][0]["raw"]["name"].strip() == ""

    filtered = client.get(
        f"/api/imports/{detail['id']}/errors", params={"include_warnings": "false"}
    )
    assert filtered.status_code == 200
    assert filtered.json()["item_count"] == 1


def test_repeat_import_updates_existing_and_preserves_manual_fields(client):
    first_csv = "\n".join(
        [
            "name,website,email,phone,address,lat,lng,description",
            (
                "Dunav Soft DOO,https://dunavsoft.rs,info@dunavsoft.rs,+381 21 111 222,"
                "Zmaj Jovina 1,45.255,19.845,Initial description"
            ),
        ]
    )
    first_batch = _preview_ok(client, first_csv, filename="first.csv")
    committed = _commit(client, first_batch["id"])
    company_id = committed["result"]["created_company_ids"][0]

    # Manual edits must be protected from later imports.
    patched = client.patch(
        f"/api/companies/{company_id}",
        json={
            "website": "https://manual.dunavsoft.rs",
            "description": "Manual description",
            "category": "it",
        },
    )
    assert patched.status_code == 200, patched.text
    manual_fields = set(patched.json()["manual_fields"])
    assert {"website", "description", "category"} <= manual_fields

    second_csv = "\n".join(
        [
            "name,website,email,phone,address,lat,lng,description,category,sourceUrl",
            (
                "Dunav Soft DOO,https://dunavsoft.rs,info@dunavsoft.rs,"
                "+381 21 111 222;+381 21 333 444,\"Zmaj Jovina 1, Novi Sad\",45.2555,19.8455,"
                "Imported description,logistics,https://source.example/dunav"
            ),
        ]
    )
    second_preview = _preview_ok(client, second_csv, filename="second.csv")
    assert second_preview["preview"]["summary"]["update_count"] == 1
    row = second_preview["preview"]["rows"][0]
    assert row["action"] == "update"
    assert row["matched_company_id"] == company_id
    assert row["duplicate_matches"]
    assert any("manual" in warning.lower() for warning in row["warnings"])
    assert any("website" in warning for warning in row["warnings"])
    assert any("category" in warning for warning in row["warnings"])

    second_commit = _commit(client, second_preview["id"])
    assert second_commit["result"]["summary"]["update_count"] == 1
    assert len(_companies(client)) == 1

    detail = client.get(f"/api/companies/{company_id}").json()
    assert detail["website"] == "https://manual.dunavsoft.rs"
    assert detail["description"] == "Manual description"
    assert detail["category"] == "it"
    assert detail["latitude"] == pytest.approx(45.2555)
    assert detail["longitude"] == pytest.approx(19.8455)
    phones = {
        contact["normalized_value"]
        for contact in detail["contacts"]
        if contact["contact_type"] == "phone"
    }
    assert {"+38121111222", "+38121333444"} <= phones
    assert detail["data_quality_score"] > 0
    history_fields = {entry["field_name"] for entry in detail["verification_history"]}
    assert "description" in history_fields or "location" in history_fields
    assert any(entry["field_name"] == "location" for entry in detail["verification_history"])
    # Source link keeps the imported source URL.
    imported_links = [
        link for link in detail["sources"] if link["source_type"] == "import"
    ]
    assert any(link["source_url"] == "https://source.example/dunav" for link in imported_links)

    # Re-uploading the exact same file updates the linked record idempotently.
    repeat_preview = _preview_ok(client, second_csv, filename="second.csv")
    assert repeat_preview["preview"]["summary"]["update_count"] == 1
    assert repeat_preview["preview"]["rows"][0]["match_type"] == "source_record"
    assert repeat_preview["preview"]["rows"][0]["duplicate_matches"] == []
    _commit(client, repeat_preview["id"])
    assert len(_companies(client)) == 1

    # Committing an already committed batch is a no-op and cannot be patched.
    again = _commit(client, second_preview["id"])
    assert again["result"]["summary"]["update_count"] == 1
    conflict = client.patch(
        f"/api/imports/{second_preview['id']}", json={"mode": "create_only"}
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "conflict"


def test_protected_company_is_skipped_and_left_untouched(client):
    csv_content = "\n".join(
        [
            "name,website,email,phone",
            "Zastita DOO,https://zastita.rs,info@zastita.rs,+381 21 555 666",
        ]
    )
    first = _preview_ok(client, csv_content, filename="protected.csv")
    company_id = _commit(client, first["id"])["result"]["created_company_ids"][0]
    verified = client.post(
        f"/api/companies/{company_id}/verify",
        json={"verification_status": "verified", "note": "Manually checked"},
    )
    assert verified.status_code == 200, verified.text

    # Re-uploading the exact same file matches the protected company.
    repeat = _preview_ok(client, csv_content, filename="protected.csv")
    row = repeat["preview"]["rows"][0]
    assert row["action"] == "skip"
    assert row["matched_company_id"] == company_id
    assert "protected" in row["reason"].lower()
    repeat_commit = _commit(client, repeat["id"])
    assert repeat_commit["result"]["summary"]["skip_count"] == 1
    assert repeat_commit["result"]["summary"]["update_count"] == 0

    # A changed file matching by website domain is also skipped.
    changed = csv_content.replace("+381 21 555 666", "+381 21 777 888")
    changed_preview = _preview_ok(client, changed, filename="protected-changed.csv")
    changed_row = changed_preview["preview"]["rows"][0]
    assert changed_row["action"] == "skip"
    assert changed_row["matched_company_id"] == company_id
    _commit(client, changed_preview["id"])

    companies = _companies(client)
    assert len(companies) == 1
    detail = client.get(f"/api/companies/{company_id}").json()
    assert detail["verification_status"] == "verified"
    phones = [c for c in detail["contacts"] if c["contact_type"] == "phone"]
    assert [phone["normalized_value"] for phone in phones] == ["+38121555666"]

    report = client.get(f"/api/imports/{repeat['id']}/errors").json()
    assert report["item_count"] == 1
    assert report["items"][0]["action"] == "skip"


def test_create_only_creates_separate_record_and_flags_duplicate(client):
    csv_content = "\n".join(
        ["name,website,email,phone", "Duplikat DOO,https://duplikat.rs,info@duplikat.rs,+381 21 100 200"]
    )
    first = _preview_ok(client, csv_content, filename="dup.csv")
    original_id = _commit(client, first["id"])["result"]["created_company_ids"][0]

    preview = _preview_ok(client, csv_content, filename="dup.csv", mode="create_only")
    assert preview["mode"] == "create_only"
    row = preview["preview"]["rows"][0]
    assert row["action"] == "create"
    assert row["duplicate_matches"]
    assert any("create_only" in warning for warning in row["warnings"])
    assert preview["preview"]["summary"]["duplicate_count"] == 1

    committed = _commit(client, preview["id"])
    assert committed["result"]["summary"]["create_count"] == 1
    created_ids = committed["result"]["created_company_ids"]
    assert len(created_ids) == 1
    new_id = created_ids[0]
    assert new_id != original_id
    assert len(_companies(client)) == 2

    new_detail = client.get(f"/api/companies/{new_id}").json()
    assert new_detail["needs_review"] is True
    assert new_detail["review_reason"]
    assert new_detail["primary_email"] == "info@duplikat.rs"

    with SessionLocal() as session:
        candidates = session.scalars(select(DuplicateCandidate)).all()
        assert candidates
        assert any(
            {candidate.company_id, candidate.candidate_company_id}
            == {min(original_id, new_id), max(original_id, new_id)}
            for candidate in candidates
        )

    duplicates = client.get("/api/duplicates", params={"status": "pending"})
    assert duplicates.status_code == 200
    assert duplicates.json()


def test_json_wrapper_auto_mapping_missing_name_and_patch(client):
    payload = {
        "companies": [
            {
                "Firma Naziv": "Adria Code DOO",
                "Web Stranica": "www.adriacode.rs",
                "Grad": "Novi Sad",
                "X": "45,2555",
                "Y": "19,8455",
                "Ignored": "skip me",
            }
        ]
    }
    content = json.dumps(payload)
    initial = _preview_ok(
        client, content, filename="companies.json", content_type="application/json"
    )
    assert initial["format"] == "json"
    assert initial["columns"][:2] == ["Firma Naziv", "Web Stranica"]
    assert initial["preview"]["required_fields_unmapped"] == ["name"]
    assert initial["preview"]["rows"][0]["action"] == "invalid"
    assert any("name" in warning for warning in initial["preview"]["mapping_warnings"])

    # Committing without a name mapping is rejected.
    blocked = client.post(f"/api/imports/{initial['id']}/commit")
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "validation_error"
    assert _companies(client) == []

    new_mapping = {
        "name": "Firma Naziv",
        "website": "Web Stranica",
        "city": "Grad",
        "latitude": "X",
        "longitude": "Y",
    }
    patched = client.patch(
        f"/api/imports/{initial['id']}",
        json={"mapping": new_mapping},
    )
    assert patched.status_code == 200, patched.text
    patched_data = patched.json()
    assert patched_data["mapping"]["name"] == "Firma Naziv"
    assert patched_data["mapping"]["email"] is None
    assert patched_data["preview"]["required_fields_unmapped"] == []
    assert patched_data["preview"]["rows"][0]["action"] == "create"
    # The website column is mapped, the other columns are unmapped.
    assert patched_data["preview"]["unmapped_columns"] == ["Ignored"]

    committed = _commit(client, patched_data["id"])
    company_id = committed["result"]["created_company_ids"][0]
    company = client.get(f"/api/companies/{company_id}").json()
    assert company["name"] == "Adria Code DOO"
    assert company["website"] == "https://adriacode.rs"
    assert company["city"] == "Novi Sad"
    assert company["latitude"] == pytest.approx(45.2555)
    assert company["longitude"] == pytest.approx(19.8455)


def test_xlsx_import_with_validation_errors_and_csv_report(client):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(
        [
            "name",
            "category",
            "address",
            "lat",
            "lng",
            "website",
            "email",
            "phone",
            "linkedin",
            "facebook",
            "description",
            "sourceUrl",
        ]
    )
    sheet.append(
        [
            "Excel Transport DOO",
            "Transportation & Logistics",
            "Temerinska 5, Novi Sad",
            45.25,
            19.84,
            "https://exceltransport.rs",
            "office@exceltransport.rs",
            "+381 21 444 555",
            "",
            "",
            "Freight company",
            "https://directory.example/excel",
        ]
    )
    sheet.append(
        [
            "Broken DOO",
            "bogus",
            "",
            "not-a-number",
            19.8,
            "not a url",
            "not-an-email",
            "not-a-phone",
            "",
            "",
            "",
            "",
        ]
    )
    buffer = io.BytesIO()
    workbook.save(buffer)
    data = buffer.getvalue()

    preview = _preview_ok(
        client,
        data,
        filename="companies.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    assert preview["format"] == "xlsx"
    rows = preview["preview"]["rows"]
    assert rows[0]["action"] == "create"
    assert rows[0]["category"] == "logistics"
    assert rows[1]["action"] == "invalid"
    error_fields = {error["field"] for error in rows[1]["errors"]}
    assert {"latitude", "website", "email", "phone", "category"} <= error_fields
    assert any(
        "Latitude must be a valid number" in error["message"] for error in rows[1]["errors"]
    )
    assert preview["preview"]["summary"]["invalid_count"] == 1

    committed = _commit(client, preview["id"])
    assert committed["result"]["summary"]["create_count"] == 1
    company_id = committed["result"]["created_company_ids"][0]
    company = client.get(f"/api/companies/{company_id}").json()
    assert company["category"] == "logistics"
    assert company["latitude"] == pytest.approx(45.25)
    assert company["location_accuracy"] == "approximate"
    assert company["primary_email"] == "office@exceltransport.rs"

    csv_response = client.get(f"/api/imports/{preview['id']}/errors.csv")
    assert csv_response.status_code == 200
    assert csv_response.headers["content-type"].startswith("text/csv")
    assert "attachment" in csv_response.headers["content-disposition"]
    assert csv_response.headers["x-export-rows"] == "1"
    raw = csv_response.content
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    lines = text.splitlines()
    assert lines[0].startswith(
        "row_number,action,name,reason,matched_company_id,errors,warnings,"
        "missing_fields,name,category"
    )
    assert ",invalid,Broken DOO," in lines[1]
    assert "latitude:" in lines[1]
    assert "not-a-url" in lines[1] or "not a url" in lines[1]


def test_missing_name_mapping_and_within_file_duplicates(client):
    no_name = "title,web,phone\nAcme DOO,https://acme.rs,+381 21 000 111"
    detail = _preview_ok(client, no_name, filename="noname.csv")
    assert detail["preview"]["required_fields_unmapped"] == ["name"]
    assert detail["mapping"]["name"] is None
    assert detail["preview"]["rows"][0]["action"] == "invalid"
    assert detail["preview"]["rows"][0]["errors"][0]["field"] == "name"
    blocked = client.post(f"/api/imports/{detail['id']}/commit")
    assert blocked.status_code == 422

    duplicates = "\n".join(
        [
            "name,website,email,phone",
            "Dup DOO,https://dup.rs,info@dup.rs,+381 21 222 333",
            "Dup DOO,https://dup.rs,info@dup.rs,+381 21 222 333",
            "Unique DOO,https://unique.rs,info@unique.rs,+381 21 222 444",
        ]
    )
    preview = _preview_ok(client, duplicates, filename="duplicates.csv")
    rows = preview["preview"]["rows"]
    assert [row["action"] for row in rows] == ["create", "skip", "create"]
    assert rows[1]["duplicate_row_number"] == 1
    assert rows[1]["match_type"] == "within_file_duplicate"
    assert rows[1]["duplicate_matches"][0]["row_number"] == 1
    assert preview["preview"]["summary"]["skip_count"] == 1
    assert preview["preview"]["summary"]["create_count"] == 2

    committed = _commit(client, preview["id"])
    summary = committed["result"]["summary"]
    assert summary["create_count"] == 2
    assert summary["skip_count"] == 1
    assert len(_companies(client)) == 2

    # create_only creates both duplicate rows and flags the reviewers.
    create_only = _preview_ok(
        client, duplicates, filename="duplicates.csv", mode="create_only"
    )
    assert [row["action"] for row in create_only["preview"]["rows"]] == [
        "create",
        "create",
        "create",
    ]
    _commit(client, create_only["id"])
    assert len(_companies(client)) == 5


def test_upload_validation_limits_and_rejection(client):
    html_json = _preview(
        client,
        "<html><body>502 Bad Gateway</body></html>",
        filename="response.json",
        content_type="application/json",
    )
    assert html_json.status_code == 422
    assert html_json.json()["error"]["code"] == "validation_error"
    assert "HTML" in html_json.json()["error"]["message"]

    unsupported = _preview(client, "name\nAcme", filename="notes.txt")
    assert unsupported.status_code == 422
    assert "Unsupported" in unsupported.json()["error"]["message"]

    empty = _preview(client, "name\n", filename="empty.csv")
    assert empty.status_code == 422

    duplicate_headers = _preview(client, "name,name\nA,B", filename="headers.csv")
    assert duplicate_headers.status_code == 422
    assert duplicate_headers.json()["error"]["details"]["duplicate_headers"] == ["name"]

    bad_json = _preview(client, "{not json", filename="bad.json")
    assert bad_json.status_code == 422

    no_files = client.post("/api/imports/preview", data={"mode": "create_or_merge"})
    assert no_files.status_code == 422

    bad_mode = _preview(client, "name\nAcme", filename="mode.csv", mode="destroy")
    assert bad_mode.status_code == 422
    assert bad_mode.json()["error"]["code"] == "validation_error"

    bad_mapping_json = _preview(
        client, "name\nAcme", filename="mapping.csv", mapping="{broken"
    )
    assert bad_mapping_json.status_code == 422
    assert "mapping JSON" in bad_mapping_json.json()["error"]["message"]

    unknown_field = _preview(
        client, "name\nAcme", filename="mapping.csv", mapping={"bogus": "name"}
    )
    assert unknown_field.status_code == 422
    assert "Unknown mapping field" in unknown_field.json()["error"]["message"]

    unknown_column = _preview(
        client, "name\nAcme", filename="mapping.csv", mapping={"name": "missing"}
    )
    assert unknown_column.status_code == 422
    assert "does not exist" in unknown_column.json()["error"]["message"]

    duplicate_column = _preview(
        client,
        "name,website\nAcme,https://acme.rs",
        filename="mapping.csv",
        mapping={"name": "name", "website": "name"},
    )
    assert duplicate_column.status_code == 422
    assert "more than one field" in duplicate_column.json()["error"]["message"]

    too_many_rows = "name\n" + "\n".join(f"Company {index}" for index in range(5001))
    oversized_rows = _preview(client, too_many_rows, filename="many.csv")
    assert oversized_rows.status_code == 422
    assert "data rows" in oversized_rows.json()["error"]["message"]


def test_validation_details_for_coordinates_category_and_contacts(client):
    csv_content = "\n".join(
        [
            "name,category,lat,lng,location_accuracy,email,emails,phone,phones,linkedin,website",
            (
                "Valid DOO,IT,45.255,19.845,street,a@valid.rs;bad,b@valid.rs;also-bad,"
                "+381 21 123 456;+381 21 123 457,+,https://linkedin.com/company/valid,"
                "https://valid.rs"
            ),
            (
                "No Coords DOO,IT,,,exact,info@nocoords.rs,,+381 21 000 000,,,"
                "https://nocoords.rs"
            ),
            "Only Lat DOO,IT,45.25,,,info@onlylat.rs,,+381 21 000 001,,,https://onlylat.rs",
        ]
    )
    preview = _preview_ok(client, csv_content, filename="details.csv")
    rows = preview["preview"]["rows"]
    assert rows[0]["action"] == "invalid"
    errors = rows[0]["errors"]
    error_fields = {error["field"] for error in errors}
    assert {"email", "emails", "phones"} <= error_fields
    messages = " ".join(error["message"] for error in errors)
    assert "Invalid email address" in messages
    assert "Invalid phone number" in messages

    assert rows[1]["action"] == "create"
    assert "location_accuracy ignored because coordinates are missing" in rows[1]["warnings"]
    assert "coordinates" in rows[1]["missing_fields"]

    assert rows[2]["action"] == "invalid"
    assert any(
        "Both latitude and longitude" in error["message"] for error in rows[2]["errors"]
    )


def test_import_history_pagination_and_not_found(client):
    csv_content = "name\nAlpha DOO"
    first = _preview_ok(client, csv_content, filename="alpha.csv")
    second = _preview_ok(client, "name\nBeta DOO", filename="beta.csv")
    _commit(client, first["id"])

    listing = client.get("/api/imports")
    assert listing.status_code == 200
    data = listing.json()
    assert data["total"] == 2
    assert data["items"][0]["id"] == second["id"]
    assert data["items"][1]["status"] == "committed"

    filtered = client.get("/api/imports", params={"status": "committed"})
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["id"] == first["id"]

    bad_status = client.get("/api/imports", params={"status": "bogus"})
    assert bad_status.status_code == 422

    detail = client.get(f"/api/imports/{second['id']}")
    assert detail.status_code == 200
    assert detail.json()["preview"]["summary"]["create_count"] == 1

    assert client.get("/api/imports/999999").status_code == 404
    assert client.post("/api/imports/999999/commit").status_code == 404
    assert client.get("/api/imports/999999/errors").status_code == 404
    assert client.get("/api/imports/999999/errors.csv").status_code == 404
    assert client.patch("/api/imports/999999", json={}).status_code == 404
