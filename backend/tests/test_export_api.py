"""API tests for CSV/XLSX export."""

from __future__ import annotations

import csv
import io

import pytest
from openpyxl import load_workbook

from app.services.export import EXPORT_COLUMNS


def _seed(client):
    alfa = client.post(
        "/api/companies",
        json={
            "name": "Alfa Softver",
            "description": "Razvoj softvera",
            "website": "https://alfasoft.rs",
            "address": "Bulevar Oslobođenja 12, Novi Sad",
            "latitude": 45.2551,
            "longitude": 19.8452,
            "category": "it",
            "emails": ["office@alfasoft.rs", "sales@alfasoft.rs"],
            "phones": ["+381 64 100 0001"],
            "contacts": [
                {"contact_type": "linkedin", "value": "linkedin.com/company/alfasoft"},
                {"contact_type": "website", "value": "https://alfasoft.rs/kontakt"},
            ],
        },
    )
    assert alfa.status_code == 201, alfa.text
    dunav = client.post(
        "/api/companies",
        json={
            "name": "Dunav Transport",
            "description": "Transport robe i logistika",
            "website": "https://dunavtransport.rs",
            "category": "logistics",
            "phones": ["064 200 0002"],
        },
    )
    assert dunav.status_code == 201, dunav.text
    pekara = client.post(
        "/api/companies",
        json={"name": "Gradska Pekara", "category": "other"},
    )
    assert pekara.status_code == 201, pekara.text
    return alfa.json(), dunav.json(), pekara.json()


def _parse_csv(content: bytes) -> tuple[list[str], list[dict[str, str]]]:
    assert content.startswith(b"\xef\xbb\xbf"), "CSV must start with a UTF-8 BOM"
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    rows = list(reader)
    return list(reader.fieldnames or []), rows


def test_csv_export_full_filtered_and_selected(client):
    _seed(client)

    response = client.get("/api/export/companies.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    assert ".csv" in response.headers["content-disposition"]
    assert response.headers["x-export-rows"] == "3"
    assert response.headers["x-export-total"] == "3"
    assert response.headers["x-export-limited"] == "false"

    fieldnames, rows = _parse_csv(response.content)
    assert fieldnames == EXPORT_COLUMNS
    assert len(rows) == 3
    by_name = {row["name"]: row for row in rows}
    assert set(by_name) == {"Alfa Softver", "Dunav Transport", "Gradska Pekara"}

    alfa = by_name["Alfa Softver"]
    assert int(alfa["company_id"]) > 0
    assert alfa["category"] == "it"
    assert alfa["category_label"] == "IT"
    assert alfa["primary_email"] == "office@alfasoft.rs"
    assert alfa["emails"] == "office@alfasoft.rs; sales@alfasoft.rs"
    assert alfa["primary_phone"] == "+381641000001"
    assert alfa["phones"] == "+381641000001"
    assert alfa["websites"] == "https://alfasoft.rs/kontakt"
    assert "linkedin: linkedin.com/company/alfasoft" in alfa["other_contacts"]
    assert alfa["sources"] == "Manual entry"
    assert alfa["source_urls"] == "https://alfasoft.rs"
    assert alfa["verification_status"] == "unverified"
    assert alfa["needs_review"] == "false"
    assert alfa["district"] == ""
    assert float(alfa["data_quality_score"]) > 60

    dunav = by_name["Dunav Transport"]
    assert dunav["category"] == "logistics"
    assert dunav["primary_email"] == ""
    assert dunav["phones"] == "+381642000002"
    assert dunav["emails"] == ""

    pekara = by_name["Gradska Pekara"]
    assert pekara["category"] == "other"
    assert pekara["primary_phone"] == ""
    assert pekara["source_urls"] == ""

    filtered = client.get("/api/export/companies.csv?category=it")
    assert filtered.status_code == 200
    names = [row["name"] for row in _parse_csv(filtered.content)[1]]
    assert names == ["Alfa Softver"]
    assert filtered.headers["x-export-rows"] == "1"
    assert filtered.headers["x-export-total"] == "1"

    by_email = client.get("/api/export/companies.csv?has_email=true")
    assert [row["name"] for row in _parse_csv(by_email.content)[1]] == ["Alfa Softver"]

    by_query = client.get("/api/export/companies.csv?q=logistika")
    assert [row["name"] for row in _parse_csv(by_query.content)[1]] == ["Dunav Transport"]

    by_quality = client.get("/api/export/companies.csv?min_quality=40")
    assert sorted(row["name"] for row in _parse_csv(by_quality.content)[1]) == [
        "Alfa Softver",
        "Dunav Transport",
    ]
    top_quality = client.get("/api/export/companies.csv?min_quality=50")
    assert [row["name"] for row in _parse_csv(top_quality.content)[1]] == ["Alfa Softver"]

    ids = [row["company_id"] for row in rows if row["name"] != "Gradska Pekara"]
    selected = client.get(
        "/api/export/companies.csv", params={"ids": [ids[0], ids[1]]}
    )
    assert selected.status_code == 200
    selected_rows = _parse_csv(selected.content)[1]
    assert sorted(row["name"] for row in selected_rows) == ["Alfa Softver", "Dunav Transport"]
    assert selected.headers["x-export-rows"] == "2"
    assert selected.headers["x-export-total"] == "2"

    comma_ids = client.get(f"/api/export/companies.csv?ids={ids[0]},{ids[1]}")
    assert comma_ids.headers["x-export-rows"] == "2"

    sorted_asc = client.get("/api/export/companies.csv?sort_by=name&sort_order=asc")
    assert [row["name"] for row in _parse_csv(sorted_asc.content)[1]] == [
        "Alfa Softver",
        "Dunav Transport",
        "Gradska Pekara",
    ]

    empty = client.get("/api/export/companies.csv?q=zzzznothing")
    assert empty.status_code == 200
    empty_fields, empty_rows = _parse_csv(empty.content)
    assert empty_fields == EXPORT_COLUMNS
    assert empty_rows == []
    assert empty.headers["x-export-rows"] == "0"

    bad_ids = client.get("/api/export/companies.csv?ids=abc")
    assert bad_ids.status_code == 422
    assert bad_ids.json()["error"]["code"] == "validation_error"


def test_xlsx_export_full_and_filtered(client):
    alfa, _, _ = _seed(client)

    response = client.get("/api/export/companies.xlsx")
    assert response.status_code == 200
    assert "spreadsheetml" in response.headers["content-type"]
    assert "attachment" in response.headers["content-disposition"]
    assert ".xlsx" in response.headers["content-disposition"]
    assert response.headers["x-export-rows"] == "3"
    assert response.headers["x-export-total"] == "3"
    assert response.headers["x-export-limited"] == "false"

    workbook = load_workbook(io.BytesIO(response.content))
    assert workbook.sheetnames == ["Companies"]
    sheet = workbook["Companies"]
    assert sheet.freeze_panes == "A2"
    header = [cell.value for cell in sheet[1]]
    assert header == EXPORT_COLUMNS
    assert sheet.max_row == 4
    assert sheet.max_column == len(EXPORT_COLUMNS)

    index = {name: position for position, name in enumerate(EXPORT_COLUMNS)}
    rows = {}
    for row in sheet.iter_rows(min_row=2, values_only=True):
        rows[row[index["name"]]] = row
    assert set(rows) == {"Alfa Softver", "Dunav Transport", "Gradska Pekara"}
    alfa_row = rows["Alfa Softver"]
    assert alfa_row[index["company_id"]] == alfa["id"]
    assert alfa_row[index["primary_email"]] == "office@alfasoft.rs"
    assert alfa_row[index["category_label"]] == "IT"
    assert alfa_row[index["latitude"]] == 45.2551
    assert isinstance(alfa_row[index["data_quality_score"]], (int, float))

    filtered = client.get("/api/export/companies.xlsx?category=logistics")
    assert filtered.status_code == 200
    assert filtered.headers["x-export-rows"] == "1"
    workbook = load_workbook(io.BytesIO(filtered.content))
    sheet = workbook["Companies"]
    assert sheet.max_row == 2
    assert sheet.cell(row=2, column=index["name"] + 1).value == "Dunav Transport"

    bad = client.get("/api/export/companies.xlsx?ids=-5")
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "validation_error"
