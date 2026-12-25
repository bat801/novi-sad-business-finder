"""Shared string enum values stored in database columns and API payloads."""

from enum import Enum


class CompanyCategory(str, Enum):
    IT = "it"
    LOGISTICS = "logistics"
    OTHER = "other"
    UNCERTAIN = "uncertain"


class ContactType(str, Enum):
    EMAIL = "email"
    PHONE = "phone"
    WEBSITE = "website"
    LINKEDIN = "linkedin"
    FACEBOOK = "facebook"
    INSTAGRAM = "instagram"
    OTHER = "other"


class VerificationStatus(str, Enum):
    DISCOVERED = "discovered"
    SOURCE_CONFIRMED = "source_confirmed"
    PARTIALLY_VERIFIED = "partially_verified"
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    INVALID = "invalid"
    NEEDS_REVIEW = "needs_review"


# Order used when deciding whether automatically collected data may upgrade a status.
VERIFICATION_RANK: dict[str, int] = {
    VerificationStatus.INVALID.value: 0,
    VerificationStatus.UNVERIFIED.value: 1,
    VerificationStatus.NEEDS_REVIEW.value: 1,
    VerificationStatus.DISCOVERED.value: 2,
    VerificationStatus.SOURCE_CONFIRMED.value: 3,
    VerificationStatus.PARTIALLY_VERIFIED.value: 4,
    VerificationStatus.VERIFIED.value: 5,
}

# Statuses that represent a human decision and must never be overwritten by automation.
HUMAN_VERIFICATION_STATUSES = {
    VerificationStatus.VERIFIED.value,
    VerificationStatus.INVALID.value,
}


class LocationAccuracy(str, Enum):
    EXACT = "exact"
    BUILDING = "building"
    STREET = "street"
    APPROXIMATE = "approximate"
    UNKNOWN = "unknown"


LOCATION_ACCURACY_LABELS: dict[str, str] = {
    LocationAccuracy.EXACT.value: "Exact coordinates",
    LocationAccuracy.BUILDING.value: "Building-level",
    LocationAccuracy.STREET.value: "Street-level",
    LocationAccuracy.APPROXIMATE.value: "Approximate",
    LocationAccuracy.UNKNOWN.value: "Unknown",
}


class DiscoveryStatus(str, Enum):
    DISCOVERED = "discovered"
    ENRICHED = "enriched"
    NEEDS_ENRICHMENT = "needs_enrichment"
    ARCHIVED = "archived"
    MANUAL = "manual"


class DiscoveryRunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_RUN_STATUSES = {DiscoveryRunStatus.PENDING.value, DiscoveryRunStatus.RUNNING.value}


class RunStepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class EnrichmentJobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_ENRICHMENT_STATUSES = {
    EnrichmentJobStatus.PENDING.value,
    EnrichmentJobStatus.RUNNING.value,
}


class DiscoveryEnrichmentStatus(str, Enum):
    SOURCE_INGESTED = "source_ingested"
    WEBSITE_ENRICHED = "website_enriched"
    WEBSITE_NEEDS_REVIEW = "website_needs_review"
    WEBSITE_FAILED = "website_failed"
    WEBSITE_SKIPPED_NO_WEBSITE = "website_skipped_no_website"
    WEBSITE_SKIPPED_LIMIT = "website_skipped_limit"
    WEBSITE_CANCELLED = "website_cancelled"


DISCOVERY_ENRICHMENT_COMPLETE_STATUSES = {
    DiscoveryEnrichmentStatus.WEBSITE_ENRICHED.value,
    DiscoveryEnrichmentStatus.WEBSITE_NEEDS_REVIEW.value,
    DiscoveryEnrichmentStatus.WEBSITE_SKIPPED_NO_WEBSITE.value,
}


class SourceType(str, Enum):
    OSM = "osm"
    APR = "apr"
    DIRECTORY = "directory"
    WEBSITE = "website"
    MANUAL = "manual"
    IMPORT = "import"
    FIXTURE = "fixture"
    OTHER = "other"


class ReliabilityLevel(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class DuplicateStatus(str, Enum):
    PENDING = "pending"
    MERGED = "merged"
    DISMISSED = "dismissed"


class ImportMode(str, Enum):
    CREATE_OR_MERGE = "create_or_merge"
    CREATE_ONLY = "create_only"


class ImportBatchStatus(str, Enum):
    PREVIEWED = "previewed"
    COMMITTED = "committed"


class ImportRowAction(str, Enum):
    CREATE = "create"
    UPDATE = "update"
    SKIP = "skip"
    INVALID = "invalid"
    FAILED = "failed"


CATEGORY_LABELS: dict[str, str] = {
    CompanyCategory.IT.value: "IT",
    CompanyCategory.LOGISTICS.value: "Transportation & Logistics",
    CompanyCategory.OTHER.value: "Other",
    CompanyCategory.UNCERTAIN.value: "Uncertain",
}
