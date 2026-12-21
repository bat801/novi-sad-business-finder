"""Pydantic schemas for companies, contacts, sources, districts and duplicates."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field, field_validator

from app.models.enums import (
    CompanyCategory,
    ContactType,
    DiscoveryStatus,
    LocationAccuracy,
    VerificationStatus,
)
from app.schemas.common import APIModel


# --- Reference data ---------------------------------------------------------


class SourceRead(APIModel):
    id: int
    name: str
    source_type: str
    source_url: str | None = None
    terms_url: str | None = None
    reliability_level: str
    description: str | None = None
    company_count: int = 0


class DistrictRead(APIModel):
    id: int
    name: str
    city: str
    boundary_source: str | None = None
    has_boundary: bool = False
    company_count: int = 0


class DistrictFeatureProperties(APIModel):
    id: int
    name: str
    city: str
    boundary_source: str | None = None
    company_count: int = 0


class DistrictFeature(APIModel):
    type: str = "Feature"
    id: int
    properties: DistrictFeatureProperties
    geometry: dict[str, Any]


class DistrictFeatureCollection(APIModel):
    type: str = "FeatureCollection"
    features: list[DistrictFeature] = Field(default_factory=list)


# --- Contacts ---------------------------------------------------------------


class ContactRead(APIModel):
    id: int
    company_id: int
    contact_type: str
    value: str
    normalized_value: str
    is_primary: bool
    verification_status: str
    source_id: int | None = None
    source_name: str | None = None
    source_url: str | None = None
    collected_at: datetime
    last_verified_at: datetime | None = None


class ContactCreate(APIModel):
    contact_type: ContactType
    value: str = Field(min_length=1, max_length=1000)
    is_primary: bool = False
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    source_id: int | None = None
    source_url: str | None = Field(default=None, max_length=1000)


class ContactUpdate(APIModel):
    value: str | None = Field(default=None, min_length=1, max_length=1000)
    is_primary: bool | None = None
    verification_status: VerificationStatus | None = None
    source_url: str | None = Field(default=None, max_length=1000)

    @field_validator("value")
    @classmethod
    def _value_not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("value must not be blank")
        return value


# --- Company sources / audit -------------------------------------------------


class CompanySourceRead(APIModel):
    id: int
    source_id: int
    source_name: str | None = None
    source_type: str | None = None
    source_reliability: str | None = None
    source_record_id: str | None = None
    source_url: str | None = None
    collected_at: datetime
    last_seen_at: datetime


class VerificationHistoryRead(APIModel):
    id: int
    field_name: str
    old_value: str | None = None
    new_value: str | None = None
    verification_status: str | None = None
    verification_source: str
    note: str | None = None
    checked_at: datetime


# --- Companies --------------------------------------------------------------


class _CompanyFields(APIModel):
    id: int
    name: str
    normalized_name: str
    category: str
    category_label: str
    classification_confidence: float | None = None
    confidence_label: str
    classification_source: str | None = None
    description: str | None = None
    registration_number: str | None = None
    tax_number: str | None = None
    website: str | None = None
    website_domain: str | None = None
    address: str | None = None
    city: str
    district_id: int | None = None
    district_name: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    location_accuracy: str
    location_source: str | None = None
    normalized_address: str | None = None
    geocoding_provider: str | None = None
    geocoded_at: datetime | None = None
    discovery_status: str
    data_quality_score: float
    verification_status: str
    last_verified_at: datetime | None = None
    needs_review: bool
    review_reason: str | None = None
    manual_fields: list[str]
    merged_into_id: int | None = None
    last_discovered_at: datetime | None = None
    primary_email: str | None = None
    primary_phone: str | None = None
    email_count: int
    phone_count: int
    has_email: bool
    has_phone: bool
    has_website: bool
    source_count: int
    created_at: datetime
    updated_at: datetime


class CompanySummary(_CompanyFields):
    pass


class CompanyDetail(_CompanyFields):
    classification_signals: list[dict[str, Any]] = Field(default_factory=list)
    data_quality_breakdown: dict[str, Any] = Field(default_factory=dict)
    contacts: list[ContactRead] = Field(default_factory=list)
    sources: list[CompanySourceRead] = Field(default_factory=list)
    verification_history: list[VerificationHistoryRead] = Field(default_factory=list)


class CompanyMapPoint(APIModel):
    id: int
    name: str
    category: str
    category_label: str
    latitude: float
    longitude: float
    location_accuracy: str = "unknown"
    district_id: int | None = None
    district_name: str | None = None
    address: str | None = None
    website: str | None = None
    verification_status: str
    data_quality_score: float
    has_email: bool
    has_phone: bool
    primary_email: str | None = None
    primary_phone: str | None = None
    needs_review: bool


class MapResponse(APIModel):
    items: list[CompanyMapPoint]
    total: int
    truncated: bool = False


class CompanyCreate(APIModel):
    name: str = Field(min_length=1, max_length=500)
    category: CompanyCategory | None = None
    description: str | None = Field(default=None, max_length=10000)
    website: str | None = Field(default=None, max_length=1000)
    address: str | None = Field(default=None, max_length=1000)
    city: str | None = Field(default=None, max_length=200)
    registration_number: str | None = Field(default=None, max_length=64)
    tax_number: str | None = Field(default=None, max_length=64)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    location_accuracy: LocationAccuracy | None = None
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    discovery_status: DiscoveryStatus | None = None
    emails: list[str] = Field(default_factory=list, max_length=50)
    phones: list[str] = Field(default_factory=list, max_length=50)
    contacts: list[ContactCreate] = Field(default_factory=list, max_length=100)
    source_id: int | None = None
    allow_duplicate: bool = False

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name must not be blank")
        return value


class CompanyUpdate(APIModel):
    name: str | None = Field(default=None, min_length=1, max_length=500)
    category: CompanyCategory | None = None
    description: str | None = Field(default=None, max_length=10000)
    website: str | None = Field(default=None, max_length=1000)
    address: str | None = Field(default=None, max_length=1000)
    city: str | None = Field(default=None, max_length=200)
    registration_number: str | None = Field(default=None, max_length=64)
    tax_number: str | None = Field(default=None, max_length=64)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    location_accuracy: LocationAccuracy | None = None
    needs_review: bool | None = None
    review_reason: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("name must not be blank")
        return value


class VerifyCompanyRequest(APIModel):
    verification_status: VerificationStatus
    note: str | None = Field(default=None, max_length=2000)
    verification_source: str | None = Field(default=None, max_length=100)


class GeocodeCompanyRequest(APIModel):
    address: str | None = Field(default=None, max_length=1000)
    overwrite_manual: bool = False


class MergeCompanyRequest(APIModel):
    duplicate_company_id: int


# --- Duplicate candidates ---------------------------------------------------


class DuplicateCandidateRead(APIModel):
    id: int
    company_id: int
    company_name: str
    company_category: str | None = None
    candidate_company_id: int
    candidate_company_name: str
    candidate_company_category: str | None = None
    score: float
    reasons: list[dict[str, Any]] = Field(default_factory=list)
    status: str
    created_at: datetime
    resolved_at: datetime | None = None


class DuplicateResolveRequest(APIModel):
    primary_company_id: int | None = None
    note: str | None = Field(default=None, max_length=1000)


class DuplicateMatchRead(APIModel):
    company_id: int
    name: str
    website: str | None = None
    category: str | None = None
    score: float
    auto_merge: bool
    match_type: str
    reasons: list[dict[str, Any]] = Field(default_factory=list)
