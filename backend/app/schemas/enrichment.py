"""Pydantic schemas for website enrichment jobs."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from app.schemas.common import APIModel


class WebsiteEnrichmentRequest(APIModel):
    website_url: str | None = Field(default=None, max_length=1000)


class WebsiteEnrichmentJobRead(APIModel):
    id: int
    company_id: int
    requested_url: str | None = None
    website_url: str | None = None
    website_domain: str | None = None
    status: str
    pages_fetched: int = 0
    identity_matched: bool | None = None
    identity_evidence: dict[str, Any] | None = None
    summary: dict[str, Any] | None = None
    warnings: list[str] = Field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    origin: str
    discovery_run_id: int | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
