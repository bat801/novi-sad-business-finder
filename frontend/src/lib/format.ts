import type { Category, VerificationStatus } from "@/types";

export const CATEGORY_LABELS: Record<string, string> = {
  it: "IT",
  logistics: "Transportation & Logistics",
  other: "Other",
  uncertain: "Uncertain",
};

export const CATEGORY_SHORT_LABELS: Record<string, string> = {
  it: "IT",
  logistics: "Logistics",
  other: "Other",
  uncertain: "Uncertain",
};

export const VERIFICATION_LABELS: Record<string, string> = {
  discovered: "Discovered",
  source_confirmed: "Source confirmed",
  partially_verified: "Partially verified",
  verified: "Verified",
  unverified: "Unverified",
  invalid: "Invalid",
  needs_review: "Needs review",
};

export const CONTACT_TYPE_LABELS: Record<string, string> = {
  email: "Email",
  phone: "Phone",
  website: "Website",
  linkedin: "LinkedIn",
  facebook: "Facebook",
  instagram: "Instagram",
  other: "Other",
};

export const DISCOVERY_STATUS_LABELS: Record<string, string> = {
  discovered: "Discovered",
  enriched: "Enriched",
  needs_enrichment: "Needs enrichment",
  archived: "Archived",
  manual: "Manual entry",
};

export const LOCATION_ACCURACY_LABELS: Record<string, string> = {
  exact: "Exact coordinates",
  building: "Building-level",
  street: "Street-level",
  approximate: "Approximate",
  unknown: "Unknown",
};

export const GEOCODING_PROVIDER_LABELS: Record<string, string> = {
  nominatim: "Nominatim (OpenStreetMap)",
};

export const LOCATION_SOURCE_LABELS: Record<string, string> = {
  manual: "Manual entry",
};

export const SOURCE_TYPE_LABELS: Record<string, string> = {
  osm: "OpenStreetMap",
  apr: "APR registry",
  directory: "Public directory",
  website: "Official website",
  manual: "Manual",
  import: "CSV/JSON import",
  fixture: "Test fixture",
  other: "Other",
};

export const RELIABILITY_LABELS: Record<string, string> = {
  high: "High reliability",
  medium: "Medium reliability",
  low: "Low reliability",
};

export const DISCOVERY_RUN_STATUS_LABELS: Record<string, string> = {
  pending: "Queued",
  running: "Running",
  completed: "Completed",
  completed_with_errors: "Completed with errors",
  failed: "Failed",
  cancelled: "Cancelled",
};

export const RUN_STEP_STATUS_LABELS: Record<string, string> = {
  pending: "Pending",
  running: "Running",
  completed: "Completed",
  failed: "Failed",
  skipped: "Skipped",
};

export const GEOGRAPHIC_SCOPE_LABELS: Record<string, string> = {
  city: "Novi Sad only",
  wider: "Wider Novi Sad area",
};

export const ENRICHMENT_JOB_STATUS_LABELS: Record<string, string> = {
  pending: "Queued",
  running: "Scanning",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
};

export const DISCOVERY_ENRICHMENT_STATUS_LABELS: Record<string, string> = {
  source_ingested: "Source ingested",
  website_enriched: "Website enriched",
  website_needs_review: "Needs review",
  website_failed: "Website failed",
  website_skipped_no_website: "No website",
  website_skipped_limit: "Skipped (limit)",
  website_cancelled: "Cancelled",
};

export const ENRICHMENT_OUTCOME_LABELS: Record<string, string> = {
  added: "Added",
  upgraded: "Upgraded",
  existing: "Existing",
};

export const IMPORT_MODE_LABELS: Record<string, string> = {
  create_or_merge: "Merge with existing records",
  create_only: "Create new records only",
};

export const IMPORT_BATCH_STATUS_LABELS: Record<string, string> = {
  previewed: "Previewed",
  committed: "Committed",
};

export const IMPORT_ACTION_LABELS: Record<string, string> = {
  create: "Create",
  update: "Update",
  skip: "Skip",
  invalid: "Invalid",
  failed: "Failed",
};

export const IMPORT_MISSING_FIELD_LABELS: Record<string, string> = {
  website: "Website",
  email: "Email",
  phone: "Phone",
  address: "Address",
  coordinates: "Coordinates",
};

export const VERIFICATION_STATUSES: VerificationStatus[] = [
  "unverified",
  "discovered",
  "source_confirmed",
  "partially_verified",
  "verified",
  "needs_review",
  "invalid",
];

export const CATEGORIES: Category[] = ["it", "logistics", "other", "uncertain"];

export function categoryLabel(value: string | null | undefined): string {
  if (!value) {
    return "Uncategorized";
  }
  return CATEGORY_LABELS[value] ?? value;
}

export function verificationLabel(value: string | null | undefined): string {
  if (!value) {
    return "Unknown";
  }
  return VERIFICATION_LABELS[value] ?? value;
}

export function contactTypeLabel(value: string): string {
  return CONTACT_TYPE_LABELS[value] ?? value;
}

export function discoveryStatusLabel(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  return DISCOVERY_STATUS_LABELS[value] ?? value;
}

export function accuracyLabel(value: string | null | undefined): string {
  if (!value) {
    return "Unknown";
  }
  return LOCATION_ACCURACY_LABELS[value] ?? value;
}

export function geocodingProviderLabel(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  return GEOCODING_PROVIDER_LABELS[value] ?? value;
}

export function locationSourceLabel(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  if (LOCATION_SOURCE_LABELS[value]) {
    return LOCATION_SOURCE_LABELS[value];
  }
  if (value.startsWith("geocoder:")) {
    return `Geocoder: ${geocodingProviderLabel(value.slice("geocoder:".length))}`;
  }
  if (value.startsWith("discovery:")) {
    return `Discovery: ${value.slice("discovery:".length)}`;
  }
  return value;
}

export function sourceTypeLabel(value: string | null | undefined): string {
  if (!value) {
    return "Unknown";
  }
  return SOURCE_TYPE_LABELS[value] ?? value;
}

export function reliabilityLabel(value: string | null | undefined): string {
  if (!value) {
    return "Unknown reliability";
  }
  return RELIABILITY_LABELS[value] ?? value;
}

export function discoveryRunStatusLabel(value: string | null | undefined): string {
  if (!value) {
    return "Unknown";
  }
  return DISCOVERY_RUN_STATUS_LABELS[value] ?? value;
}

export function runStepStatusLabel(value: string | null | undefined): string {
  if (!value) {
    return "Unknown";
  }
  return RUN_STEP_STATUS_LABELS[value] ?? value;
}

export function enrichmentJobStatusLabel(value: string | null | undefined): string {
  if (!value) {
    return "Unknown";
  }
  return ENRICHMENT_JOB_STATUS_LABELS[value] ?? value;
}

export function enrichmentStatusLabel(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  return DISCOVERY_ENRICHMENT_STATUS_LABELS[value] ?? value;
}

export function enrichmentOutcomeLabel(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  return ENRICHMENT_OUTCOME_LABELS[value] ?? value;
}

export function formatDate(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleDateString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: "UTC",
  });
}

export function formatScore(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "—";
  }
  return String(Math.round(value));
}

export function formatConfidence(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "—";
  }
  return `${Math.round(value * 100)}%`;
}

export function qualityTier(score: number | null | undefined): "high" | "medium" | "low" {
  if (score === null || score === undefined) {
    return "low";
  }
  if (score >= 75) {
    return "high";
  }
  if (score >= 50) {
    return "medium";
  }
  return "low";
}

export function confidenceTier(label: string | null | undefined): "high" | "medium" | "low" {
  if (label === "high" || label === "medium") {
    return label;
  }
  return "low";
}

export function formatCoordinates(
  latitude: number | null | undefined,
  longitude: number | null | undefined,
): string {
  if (latitude === null || latitude === undefined || longitude === null || longitude === undefined) {
    return "—";
  }
  return `${latitude.toFixed(5)}, ${longitude.toFixed(5)}`;
}

export function truncate(value: string, maxLength = 160): string {
  if (value.length <= maxLength) {
    return value;
  }
  return `${value.slice(0, maxLength - 1)}…`;
}

const FIELD_LABELS: Record<string, string> = {
  created: "Record created",
  name: "Company name",
  description: "Description",
  website: "Website",
  website_domain: "Website domain",
  address: "Address",
  city: "City",
  category: "Category",
  registration_number: "Registration number",
  tax_number: "Tax number",
  location: "Location",
  location_accuracy: "Location accuracy",
  location_source: "Location source",
  normalized_address: "Normalized address",
  geocoding_provider: "Geocoding provider",
  geocoded_at: "Geocoded at",
  district_id: "District",
  discovery_status: "Discovery status",
  verification_status: "Company verification status",
  merged_into_id: "Merged into company",
  duplicate_candidate: "Duplicate review",
  duplicate_note: "Duplicate review note",
  needs_review: "Needs review",
  review_reason: "Review reason",
  contact: "Contact",
};

export function humanizeFieldName(field: string): string {
  if (field.startsWith("contact:")) {
    const [, type = "", part = ""] = field.split(":");
    const label = CONTACT_TYPE_LABELS[type] ?? type;
    if (part === "verification_status") {
      return `${label} contact status`;
    }
    if (part === "is_primary") {
      return `${label} contact primary flag`;
    }
    return `${label} contact`;
  }
  if (FIELD_LABELS[field]) {
    return FIELD_LABELS[field];
  }
  return field
    .split("_")
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

export function formatHistoryValue(field: string, value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  if (field === "merged_into_id" || field === "district_id") {
    return `#${value}`;
  }
  if (field === "verification_status" || field.endsWith(":verification_status")) {
    return verificationLabel(value);
  }
  if (field === "category") {
    return categoryLabel(value);
  }
  if (field === "location_accuracy") {
    return accuracyLabel(value);
  }
  if (field === "location_source") {
    return locationSourceLabel(value);
  }
  if (field === "geocoding_provider") {
    return geocodingProviderLabel(value);
  }
  if (field === "geocoded_at") {
    return formatDateTime(value);
  }
  return truncate(value, 180);
}

export function formatPercentScore(score: number): string {
  return `${Math.round(score * 100)}%`;
}

export function importModeLabel(value: string | null | undefined): string {
  if (!value) {
    return "Merge with existing records";
  }
  return IMPORT_MODE_LABELS[value] ?? value;
}

export function importStatusLabel(value: string | null | undefined): string {
  if (!value) {
    return "Unknown";
  }
  return IMPORT_BATCH_STATUS_LABELS[value] ?? value;
}

export function importActionLabel(value: string | null | undefined): string {
  if (!value) {
    return "Unknown";
  }
  return IMPORT_ACTION_LABELS[value] ?? value;
}

export function importMissingFieldLabel(field: string): string {
  return IMPORT_MISSING_FIELD_LABELS[field] ?? humanizeFieldName(field);
}
