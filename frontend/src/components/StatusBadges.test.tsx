import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  AccuracyBadge,
  CategoryBadge,
  ConfidenceBadge,
  DiscoveryRunStatusBadge,
  DiscoveryStatusBadge,
  DiscoveryStepStatusBadge,
  EnrichmentJobStatusBadge,
  EnrichmentStatusBadge,
  QualityBadge,
  ReliabilityBadge,
  SourceTypeBadge,
  VerificationBadge,
} from "@/components/StatusBadges";

describe("StatusBadges", () => {
  it("renders category badges with sector-specific tones", () => {
    render(
      <div>
        <CategoryBadge category="it" />
        <CategoryBadge category="logistics" />
        <CategoryBadge category="uncertain" />
        <CategoryBadge category="other" label="Other sector" />
      </div>,
    );
    expect(screen.getByText("IT")).toHaveClass("bg-sky-50");
    expect(screen.getByText("Transportation & Logistics")).toHaveClass("bg-amber-50");
    expect(screen.getByText("Uncertain")).toHaveClass("bg-violet-50");
    expect(screen.getByText("Other sector")).toHaveClass("bg-slate-100");
  });

  it("renders verification statuses with readable labels", () => {
    render(
      <div>
        <VerificationBadge status="verified" />
        <VerificationBadge status="needs_review" />
        <VerificationBadge status="invalid" />
        <VerificationBadge status="unverified" />
      </div>,
    );
    expect(screen.getByText("Verified")).toHaveClass("bg-emerald-50");
    expect(screen.getByText("Needs review")).toHaveClass("bg-amber-50");
    expect(screen.getByText("Invalid")).toHaveClass("bg-rose-50");
    expect(screen.getByText("Unverified")).toHaveClass("bg-slate-100");
  });

  it("renders quality and confidence badges", () => {
    render(
      <div>
        <QualityBadge score={82.4} />
        <QualityBadge score={60} />
        <QualityBadge score={20} />
        <ConfidenceBadge label="high" confidence={0.9} />
        <ConfidenceBadge label="low" confidence={0.2} />
      </div>,
    );
    expect(screen.getByText("Quality 82")).toHaveClass("bg-emerald-50");
    expect(screen.getByText("Quality 60")).toHaveClass("bg-amber-50");
    expect(screen.getByText("Quality 20")).toHaveClass("bg-rose-50");
    expect(screen.getByText("High confidence 90%")).toHaveClass("bg-emerald-50");
    expect(screen.getByText("Low confidence 20%")).toHaveClass("bg-slate-100");
  });

  it("renders source, reliability, accuracy and discovery badges", () => {
    render(
      <div>
        <SourceTypeBadge type="osm" />
        <ReliabilityBadge level="high" />
        <AccuracyBadge accuracy="exact" />
        <DiscoveryStatusBadge status="enriched" />
      </div>,
    );
    expect(screen.getByText("OpenStreetMap")).toBeInTheDocument();
    expect(screen.getByText("High reliability")).toBeInTheDocument();
    expect(screen.getByText("Exact coordinates")).toBeInTheDocument();
    expect(screen.getByText("Enriched")).toBeInTheDocument();
  });

  it("renders discovery run and step status badges", () => {
    render(
      <div>
        <DiscoveryRunStatusBadge status="completed_with_errors" />
        <DiscoveryRunStatusBadge status="failed" />
        <DiscoveryRunStatusBadge status="pending" />
        <DiscoveryStepStatusBadge status="failed" />
        <DiscoveryStepStatusBadge status="skipped" />
      </div>,
    );
    expect(screen.getByText("Completed with errors")).toBeInTheDocument();
    const failedBadges = screen.getAllByText("Failed");
    expect(failedBadges).toHaveLength(2);
    expect(failedBadges[0]).toHaveClass("bg-rose-50");
    expect(screen.getByText("Queued")).toHaveClass("bg-slate-100");
    expect(screen.getByText("Skipped")).toBeInTheDocument();
  });

  it("renders website enrichment job and discovery outcome badges", () => {
    render(
      <div>
        <EnrichmentJobStatusBadge status="running" />
        <EnrichmentJobStatusBadge status="failed" />
        <EnrichmentStatusBadge status="website_enriched" />
        <EnrichmentStatusBadge status="website_failed" />
        <EnrichmentStatusBadge status="source_ingested" />
      </div>,
    );
    expect(screen.getByText("Scanning")).toHaveClass("bg-sky-50");
    expect(screen.getByText("Failed")).toHaveClass("bg-rose-50");
    expect(screen.getByText("Website enriched")).toHaveClass("bg-emerald-50");
    expect(screen.getByText("Website failed")).toHaveClass("bg-rose-50");
    expect(screen.getByText("Source ingested")).toHaveClass("bg-slate-100");
  });
});
