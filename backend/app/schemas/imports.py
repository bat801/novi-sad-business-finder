"""Pydantic schemas for import batches, previews and error reports."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from app.schemas.common import APIModel


class ImportBatchSummary(APIModel):
    id: int
    filename: str
    format: str
    file_size: int
    file_sha256: str
    mode: str
    status: str
    row_count: int
    create_count: int
    update_count: int
    skip_count: int
    invalid_count: int
    failed_count: int
    duplicate_count: int
    warning_count: int
    error_message: str | None = None
    committed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ImportBatchDetail(ImportBatchSummary):
    columns: list[str] = Field(default_factory=list)
    mapping: dict[str, str | None] = Field(default_factory=dict)
    preview: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] | None = None


class ImportBatchUpdate(APIModel):
    mapping: dict[str, str | None] | None = None
    mode: str | None = None


class ImportRowIssue(APIModel):
    row_number: int
    action: str
    name: str | None = None
    reason: str | None = None
    matched_company_id: int | None = None
    errors: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)


class ImportErrorsResponse(APIModel):
    batch_id: int
    filename: str
    status: str
    include_warnings: bool
    total_rows: int
    item_count: int
    items: list[ImportRowIssue] = Field(default_factory=list)
