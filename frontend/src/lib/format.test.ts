import { describe, expect, it } from "vitest";
import {
  accuracyLabel,
  categoryLabel,
  confidenceTier,
  contactTypeLabel,
  discoveryStatusLabel,
  enrichmentJobStatusLabel,
  enrichmentOutcomeLabel,
  enrichmentStatusLabel,
  formatConfidence,
  formatCoordinates,
  formatDate,
  formatDateTime,
  formatHistoryValue,
  formatPercentScore,
  formatScore,
  geocodingProviderLabel,
  humanizeFieldName,
  locationSourceLabel,
  qualityTier,
  reliabilityLabel,
  sourceTypeLabel,
  truncate,
  verificationLabel,
} from "@/lib/format";

describe("label helpers", () => {
  it("maps known values and falls back safely", () => {
    expect(categoryLabel("it")).toBe("IT");
    expect(categoryLabel("logistics")).toBe("Transportation & Logistics");
    expect(categoryLabel("other")).toBe("Other");
    expect(categoryLabel("uncertain")).toBe("Uncertain");
    expect(categoryLabel("mystery")).toBe("mystery");
    expect(categoryLabel(null)).toBe("Uncategorized");

    expect(verificationLabel("source_confirmed")).toBe("Source confirmed");
    expect(verificationLabel("needs_review")).toBe("Needs review");
    expect(verificationLabel(undefined)).toBe("Unknown");

    expect(contactTypeLabel("email")).toBe("Email");
    expect(contactTypeLabel("linkedin")).toBe("LinkedIn");
    expect(contactTypeLabel("fax")).toBe("fax");

    expect(discoveryStatusLabel("needs_enrichment")).toBe("Needs enrichment");
    expect(discoveryStatusLabel(null)).toBe("—");
    expect(enrichmentJobStatusLabel("running")).toBe("Scanning");
    expect(enrichmentJobStatusLabel("completed")).toBe("Completed");
    expect(enrichmentJobStatusLabel(null)).toBe("Unknown");
    expect(enrichmentStatusLabel("website_enriched")).toBe("Website enriched");
    expect(enrichmentStatusLabel("website_skipped_limit")).toBe("Skipped (limit)");
    expect(enrichmentStatusLabel(null)).toBe("—");
    expect(enrichmentOutcomeLabel("upgraded")).toBe("Upgraded");
    expect(enrichmentOutcomeLabel("other")).toBe("other");
    expect(accuracyLabel("approximate")).toBe("Approximate");
    expect(geocodingProviderLabel("nominatim")).toBe("Nominatim (OpenStreetMap)");
    expect(geocodingProviderLabel("custom")).toBe("custom");
    expect(geocodingProviderLabel(null)).toBe("—");
    expect(locationSourceLabel("manual")).toBe("Manual entry");
    expect(locationSourceLabel("geocoder:nominatim")).toBe(
      "Geocoder: Nominatim (OpenStreetMap)",
    );
    expect(locationSourceLabel("discovery:openstreetmap")).toBe("Discovery: openstreetmap");
    expect(locationSourceLabel("test")).toBe("test");
    expect(locationSourceLabel(null)).toBe("—");
    expect(sourceTypeLabel("osm")).toBe("OpenStreetMap");
    expect(reliabilityLabel("low")).toBe("Low reliability");
    expect(reliabilityLabel(null)).toBe("Unknown reliability");
  });
});

describe("number and coordinate formatting", () => {
  it("formats scores, confidence and percentages", () => {
    expect(formatScore(73.6)).toBe("74");
    expect(formatScore(null)).toBe("—");
    expect(formatConfidence(0.823)).toBe("82%");
    expect(formatConfidence(undefined)).toBe("—");
    expect(formatPercentScore(0.55)).toBe("55%");
  });

  it("classifies quality and confidence tiers", () => {
    expect(qualityTier(75)).toBe("high");
    expect(qualityTier(74.99)).toBe("medium");
    expect(qualityTier(50)).toBe("medium");
    expect(qualityTier(49.9)).toBe("low");
    expect(qualityTier(null)).toBe("low");

    expect(confidenceTier("high")).toBe("high");
    expect(confidenceTier("medium")).toBe("medium");
    expect(confidenceTier("low")).toBe("low");
    expect(confidenceTier(null)).toBe("low");
  });

  it("formats coordinates and truncates long text", () => {
    expect(formatCoordinates(45.2551, 19.8452)).toBe("45.25510, 19.84520");
    expect(formatCoordinates(null, 19.84)).toBe("—");
    expect(truncate("abcdef", 10)).toBe("abcdef");
    expect(truncate("abcdefghij", 6)).toBe("abcde…");
  });
});

describe("date formatting (UTC)", () => {
  it("formats dates and datetimes deterministically", () => {
    expect(formatDate("2026-12-18T22:32:51Z")).toBe("18 Dec 2026");
    expect(formatDate(null)).toBe("—");
    expect(formatDate("not-a-date")).toBe("not-a-date");
    const dateTime = formatDateTime("2026-12-18T22:32:51Z");
    expect(dateTime).toContain("18 Dec 2026");
    expect(dateTime).toContain("22:32");
    expect(formatDateTime(undefined)).toBe("—");
  });
});

describe("history helpers", () => {
  it("humanizes known and contact field names", () => {
    expect(humanizeFieldName("created")).toBe("Record created");
    expect(humanizeFieldName("verification_status")).toBe("Company verification status");
    expect(humanizeFieldName("discovery_status")).toBe("Discovery status");
    expect(humanizeFieldName("website_domain")).toBe("Website domain");
    expect(humanizeFieldName("normalized_address")).toBe("Normalized address");
    expect(humanizeFieldName("geocoding_provider")).toBe("Geocoding provider");
    expect(humanizeFieldName("geocoded_at")).toBe("Geocoded at");
    expect(humanizeFieldName("contact:email")).toBe("Email contact");
    expect(humanizeFieldName("contact:phone:verification_status")).toBe("Phone contact status");
    expect(humanizeFieldName("contact:facebook:is_primary")).toBe("Facebook contact primary flag");
    expect(humanizeFieldName("custom_field_name")).toBe("Custom Field Name");
  });

  it("formats history values according to the field", () => {
    expect(formatHistoryValue("verification_status", "source_confirmed")).toBe("Source confirmed");
    expect(formatHistoryValue("contact:email:verification_status", "verified")).toBe("Verified");
    expect(formatHistoryValue("category", "logistics")).toBe("Transportation & Logistics");
    expect(formatHistoryValue("location_accuracy", "street")).toBe("Street-level");
    expect(formatHistoryValue("location_source", "manual")).toBe("Manual entry");
    expect(formatHistoryValue("geocoding_provider", "nominatim")).toBe(
      "Nominatim (OpenStreetMap)",
    );
    expect(formatHistoryValue("geocoded_at", "2026-12-18T22:32:51Z")).toContain("18 Dec 2026");
    expect(formatHistoryValue("normalized_address", "Bulevar Oslobođenja 12, Novi Sad")).toBe(
      "Bulevar Oslobođenja 12, Novi Sad",
    );
    expect(formatHistoryValue("merged_into_id", "12")).toBe("#12");
    expect(formatHistoryValue("name", null)).toBe("—");
    expect(formatHistoryValue("name", "x".repeat(200))).toHaveLength(180);
  });
});
