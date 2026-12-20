"""Pydantic schemas for discovery sources, runs and discovered companies."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import ConfigDict, Field, field_validator

from app.schemas.common import APIModel


class DiscoveryRunOptions(APIModel):
    """Supported run options. Unknown options are rejected to avoid silent no-ops."""

    model_config = ConfigDict(
        from_attributes=True,
        use_enum_values=True,
        validate_default=True,
        extra="forbid",
    )

    geographic_scope: Literal["city", "wider"] = "city"
    max_records_per_source: int | None = Field(default=None, ge=1, le=5000)
    enrich_websites: bool | None = None


class DiscoveryRunCreate(APIModel):
    run_name: str = Field(min_length=1, max_length=200)
    target_city: str | None = Field(default=None, max_length=200)
    categories: list[Literal["it", "logistics"]] = Field(min_length=1, max_length=2)
    selected_sources: list[str] = Field(min_length=1, max_length=10)
    options: DiscoveryRunOptions = Field(default_factory=DiscoveryRunOptions)

    @field_validator("run_name")
    @classmethod
    def _run_name_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("run_name must not be blank")
        return stripped

    @field_validator("target_city")
    @classmethod
    def _clean_target_city(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("categories")
    @classmethod
    def _unique_categories(cls, value: list[str]) -> list[str]:
        unique: list[str] = []
        for item in value:
            if item not in unique:
                unique.append(item)
        if not unique:
            raise ValueError("At least one category must be selected")
        return unique

    @field_validator("selected_sources")
    @classmethod
    def _clean_sources(cls, value: list[str]) -> list[str]:
        unique: list[str] = []
        for item in value:
            cleaned = str(item).strip().lower()
            if not cleaned:
                raise ValueError("Source identifiers must not be blank")
            if cleaned not in unique:
                unique.append(cleaned)
        if not unique:
            raise ValueError("At least one source must be selected")
        return unique


class AdapterMetadataRead(APIModel):
    adapter_id: str
    source_name: str
    display_name: str
    source_type: str
    description: str
    what_collected: str
    origin: str
    access_requirements: str
    limitations: str
    rate_limits: str
    source_url: str | None = None
    terms_url: str | None = None
    is_available: bool = True
    availability_note: str | None = None


class DiscoveryStepRead(APIModel):
    id: int
    source_name: str
    adapter_id: str | None = None
    display_name: str | None = None
    status: str
    attempts: int = 0
    started_at: datetime | None = None
    completed_at: datetime | None = None
    discovered_count: int = 0
    new_count: int = 0
    updated_count: int = 0
    duplicate_count: int = 0
    ignored_count: int = 0
    failed_count: int = 0
    error_message: str | None = None


class DiscoveredCompanyRead(APIModel):
    company_id: int
    name: str
    category: str
    category_label: str
    city: str
    website: str | None = None
    verification_status: str
    data_quality_score: float
    needs_review: bool = False
    is_new: bool = False
    enrichment_status: str | None = None
    enrichment_error: str | None = None
    enriched_at: datetime | None = None
    linked_at: datetime


class DiscoveryRunSummary(APIModel):
    id: int
    run_name: str
    target_city: str
    selected_categories: list[str] = Field(default_factory=list)
    selected_sources: list[str] = Field(default_factory=list)
    options: dict[str, Any] = Field(default_factory=dict)
    status: str
    progress: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    discovered_count: int = 0
    new_company_count: int = 0
    updated_company_count: int = 0
    duplicate_count: int = 0
    failed_count: int = 0
    ignored_count: int = 0
    error_summary: str | None = None
    cancel_requested: bool = False
    can_retry: bool = False
    can_cancel: bool = False


class DiscoveryRunDetail(DiscoveryRunSummary):
    steps: list[DiscoveryStepRead] = Field(default_factory=list)
    companies: list[DiscoveredCompanyRead] = Field(default_factory=list)
