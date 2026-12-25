"""Parsing of uploaded CSV, JSON and XLSX import files."""

from __future__ import annotations

import csv
import io
import json
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from app.core.config import get_settings
from app.core.errors import ValidationError

WRAPPER_KEYS = ("companies", "records", "data", "items")
CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


@dataclass
class ParsedImport:
    format: str
    columns: list[str]
    rows: list[dict[str, str]]


def _sanitize_text(value: str) -> str:
    return CONTROL_CHARS_RE.sub("", value)


def cell_to_text(value: Any) -> str:
    """Convert an arbitrary CSV/JSON/XLSX cell value to safe text."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return _sanitize_text(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (int,)):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        return str(value)
    if isinstance(value, (list, tuple)):
        parts = [cell_to_text(item) for item in value if item is not None]
        return "; ".join(part for part in parts if part)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, default=str)
    return _sanitize_text(str(value))


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1250"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValidationError(
        "Could not decode the file. Use UTF-8 or Windows-1250 text encoding."
    )


def validate_headers(headers: list[str], *, max_columns: int) -> list[str]:
    cleaned = [header.strip() for header in headers]
    if not cleaned:
        raise ValidationError("The file has no header columns")
    if len(cleaned) > max_columns:
        raise ValidationError(
            f"The file has more than {max_columns} columns (limit: {max_columns})",
            details={"max_columns": max_columns, "columns": len(cleaned)},
        )
    empty_indexes = [str(index + 1) for index, name in enumerate(cleaned) if not name]
    if empty_indexes:
        raise ValidationError(
            "Column headers must not be empty",
            details={"empty_columns": empty_indexes},
        )
    if len(set(cleaned)) != len(cleaned):
        seen: set[str] = set()
        duplicates: list[str] = []
        for name in cleaned:
            if name in seen and name not in duplicates:
                duplicates.append(name)
            seen.add(name)
        raise ValidationError(
            "Column headers must be unique",
            details={"duplicate_headers": duplicates},
        )
    return cleaned


def _parse_csv(data: bytes) -> ParsedImport:
    settings = get_settings()
    text = _decode_text(data)
    if not text.strip():
        raise ValidationError("The file is empty")
    sample = "\n".join(text.splitlines()[:30])
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        counts = {candidate: sample.count(candidate) for candidate in (",", ";", "\t", "|")}
        best = max(counts, key=counts.get)
        if counts[best] > 0:
            delimiter = best

    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    headers: list[str] | None = None
    rows: list[dict[str, str]] = []
    for line_number, raw_row in enumerate(reader, start=1):
        if not raw_row or not any(str(cell).strip() for cell in raw_row):
            continue
        if headers is None:
            headers = validate_headers(raw_row, max_columns=settings.import_max_columns)
            continue
        if len(raw_row) > len(headers):
            raise ValidationError(
                f"CSV row {line_number} has {len(raw_row)} values, but the header defines "
                f"{len(headers)} columns",
                details={"line": line_number, "values": len(raw_row), "columns": len(headers)},
            )
        cells = list(raw_row) + [""] * (len(headers) - len(raw_row))
        rows.append(
            {
                header: _sanitize_text(str(cells[index]))
                for index, header in enumerate(headers)
            }
        )
        if len(rows) > settings.import_max_rows:
            raise ValidationError(
                f"The file has more than {settings.import_max_rows} data rows "
                f"(limit: {settings.import_max_rows})",
                details={"max_rows": settings.import_max_rows},
            )
    if headers is None:
        raise ValidationError("CSV file has no header row")
    if not rows:
        raise ValidationError("The file contains no data rows")
    return ParsedImport(format="csv", columns=headers, rows=rows)


def _parse_json(data: bytes) -> ParsedImport:
    settings = get_settings()
    text = _decode_text(data).lstrip("\ufeff").strip()
    if not text:
        raise ValidationError("The file is empty")
    if text.startswith("<"):
        raise ValidationError(
            "The uploaded file looks like HTML/XML, not JSON. Upload a valid JSON file."
        )
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"Invalid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"
        ) from exc

    records: list[Any]
    if isinstance(payload, list):
        records = payload
    elif isinstance(payload, dict):
        wrapped: list[Any] | None = None
        for key in WRAPPER_KEYS:
            candidate = payload.get(key)
            if isinstance(candidate, list):
                wrapped = candidate
                break
        records = wrapped if wrapped is not None else [payload]
    else:
        raise ValidationError(
            "JSON must contain an array of company objects, a single object, or an "
            "object with a companies/records/data/items array"
        )
    if not records:
        raise ValidationError("The file contains no data rows")
    if len(records) > settings.import_max_rows:
        raise ValidationError(
            f"The file has more than {settings.import_max_rows} data rows "
            f"(limit: {settings.import_max_rows})",
            details={"max_rows": settings.import_max_rows},
        )

    columns: list[str] = []
    seen_columns: set[str] = set()
    for index, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            raise ValidationError(
                f"JSON record #{index} must be an object",
                details={"record": index},
            )
        for raw_key in record.keys():
            key = cell_to_text(raw_key)
            if not key.strip():
                raise ValidationError(
                    f"JSON record #{index} contains an empty field name",
                    details={"record": index},
                )
            if key not in seen_columns:
                seen_columns.add(key)
                columns.append(key)
    columns = validate_headers(columns, max_columns=settings.import_max_columns)

    rows: list[dict[str, str]] = []
    for record in records:
        # Normalize keys with the same text conversion used for columns.
        normalized_record = {cell_to_text(key): value for key, value in record.items()}
        rows.append(
            {
                column: cell_to_text(normalized_record.get(column))
                for column in columns
            }
        )
    return ParsedImport(format="json", columns=columns, rows=rows)


def _trim_trailing_empty(values: list[Any]) -> list[Any]:
    end = len(values)
    while end > 0:
        value = values[end - 1]
        if value is None or (isinstance(value, str) and not value.strip()):
            end -= 1
        else:
            break
    return values[:end]


def _parse_xlsx(data: bytes) -> ParsedImport:
    settings = get_settings()
    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - openpyxl raises several error types
        raise ValidationError(
            "Invalid XLSX file. Upload a valid .xlsx workbook."
        ) from exc

    try:
        sheet = workbook.active
        if sheet is None:
            raise ValidationError("The workbook has no active worksheet")
        headers: list[str] | None = None
        rows: list[dict[str, str]] = []
        for row_number, raw_values in enumerate(sheet.iter_rows(values_only=True), start=1):
            values = _trim_trailing_empty(list(raw_values or ()))
            text_values = [cell_to_text(value) for value in values]
            if not any(value.strip() for value in text_values):
                continue
            if headers is None:
                headers = validate_headers(
                    text_values, max_columns=settings.import_max_columns
                )
                continue
            if len(text_values) > len(headers):
                raise ValidationError(
                    f"XLSX row {row_number} has {len(text_values)} values, but the header "
                    f"defines {len(headers)} columns",
                    details={
                        "row": row_number,
                        "values": len(text_values),
                        "columns": len(headers),
                    },
                )
            cells = text_values + [""] * (len(headers) - len(text_values))
            rows.append(
                {
                    header: cells[index]
                    for index, header in enumerate(headers)
                }
            )
            if len(rows) > settings.import_max_rows:
                raise ValidationError(
                    f"The file has more than {settings.import_max_rows} data rows "
                    f"(limit: {settings.import_max_rows})",
                    details={"max_rows": settings.import_max_rows},
                )
        if headers is None:
            raise ValidationError("XLSX file has no header row")
        if not rows:
            raise ValidationError("The file contains no data rows")
        return ParsedImport(format="xlsx", columns=headers, rows=rows)
    finally:
        workbook.close()


def parse_import_file(filename: str | None, data: bytes) -> ParsedImport:
    settings = get_settings()
    safe_name = Path(filename or "upload").name or "upload"
    extension = Path(safe_name).suffix.lower()
    if not data:
        raise ValidationError("The uploaded file is empty")
    if len(data) > settings.import_max_bytes:
        raise ValidationError(
            f"The file is too large ({len(data)} bytes). Maximum allowed size is "
            f"{settings.import_max_bytes} bytes.",
            details={"max_bytes": settings.import_max_bytes, "size": len(data)},
        )
    if extension == ".csv":
        return _parse_csv(data)
    if extension == ".json":
        return _parse_json(data)
    if extension == ".xlsx":
        return _parse_xlsx(data)
    raise ValidationError(
        "Unsupported file format. Upload a .csv, .json or .xlsx file.",
        details={"allowed_formats": ["csv", "json", "xlsx"]},
    )
