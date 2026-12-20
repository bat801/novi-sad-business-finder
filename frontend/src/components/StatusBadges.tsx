import { Badge, type BadgeTone } from "@/components/ui/Badge";
import {
  accuracyLabel,
  categoryLabel,
  confidenceTier,
  discoveryRunStatusLabel,
  discoveryStatusLabel,
  enrichmentJobStatusLabel,
  enrichmentStatusLabel,
  qualityTier,
  reliabilityLabel,
  runStepStatusLabel,
  sourceTypeLabel,
  verificationLabel,
} from "@/lib/format";

const CATEGORY_TONES: Record<string, BadgeTone> = {
  it: "sky",
  logistics: "amber",
  other: "slate",
  uncertain: "violet",
};

export function CategoryBadge({
  category,
  label,
  className,
}: {
  category: string | null | undefined;
  label?: string;
  className?: string;
}) {
  const value = category ?? "uncertain";
  return (
    <Badge tone={CATEGORY_TONES[value] ?? "slate"} className={className}>
      {label ?? categoryLabel(value)}
    </Badge>
  );
}

const VERIFICATION_TONES: Record<string, BadgeTone> = {
  verified: "emerald",
  invalid: "rose",
  needs_review: "amber",
  unverified: "slate",
  discovered: "sky",
  source_confirmed: "teal",
  partially_verified: "indigo",
};

export function VerificationBadge({
  status,
  className,
}: {
  status: string | null | undefined;
  className?: string;
}) {
  return (
    <Badge tone={VERIFICATION_TONES[status ?? ""] ?? "slate"} className={className}>
      {verificationLabel(status)}
    </Badge>
  );
}

export function ConfidenceBadge({
  label,
  confidence,
  className,
}: {
  label: string | null | undefined;
  confidence?: number | null;
  className?: string;
}) {
  const tier = confidenceTier(label);
  const tone: BadgeTone = tier === "high" ? "emerald" : tier === "medium" ? "amber" : "slate";
  const suffix =
    confidence !== null && confidence !== undefined ? ` ${Math.round(confidence * 100)}%` : "";
  return (
    <Badge tone={tone} className={className}>
      {tier === "low" ? "Low confidence" : `${tier === "high" ? "High" : "Medium"} confidence`}
      {suffix}
    </Badge>
  );
}

const QUALITY_TONES: Record<string, BadgeTone> = {
  high: "emerald",
  medium: "amber",
  low: "rose",
};

export function qualityBarClass(score: number | null | undefined): string {
  const tier = qualityTier(score);
  if (tier === "high") return "bg-emerald-500";
  if (tier === "medium") return "bg-amber-500";
  return "bg-rose-400";
}

export function QualityBadge({
  score,
  className,
}: {
  score: number | null | undefined;
  className?: string;
}) {
  const tier = qualityTier(score);
  const rounded = score === null || score === undefined ? "—" : Math.round(score);
  return (
    <Badge tone={QUALITY_TONES[tier]} className={className}>
      Quality {rounded}
    </Badge>
  );
}

const SOURCE_TYPE_TONES: Record<string, BadgeTone> = {
  osm: "emerald",
  apr: "indigo",
  directory: "violet",
  website: "sky",
  manual: "slate",
  import: "amber",
  fixture: "rose",
};

export function SourceTypeBadge({
  type,
  className,
}: {
  type: string | null | undefined;
  className?: string;
}) {
  return (
    <Badge tone={SOURCE_TYPE_TONES[type ?? ""] ?? "slate"} className={className}>
      {sourceTypeLabel(type)}
    </Badge>
  );
}

const RELIABILITY_TONES: Record<string, BadgeTone> = {
  high: "emerald",
  medium: "amber",
  low: "rose",
};

export function ReliabilityBadge({
  level,
  className,
}: {
  level: string | null | undefined;
  className?: string;
}) {
  return (
    <Badge tone={RELIABILITY_TONES[level ?? ""] ?? "slate"} className={className}>
      {reliabilityLabel(level)}
    </Badge>
  );
}

export function DiscoveryStatusBadge({
  status,
  className,
}: {
  status: string | null | undefined;
  className?: string;
}) {
  const tone: BadgeTone =
    status === "archived"
      ? "slate"
      : status === "manual"
        ? "indigo"
        : status === "enriched"
          ? "emerald"
          : status === "needs_enrichment"
            ? "amber"
            : "sky";
  return (
    <Badge tone={tone} className={className}>
      {discoveryStatusLabel(status)}
    </Badge>
  );
}

export function AccuracyBadge({
  accuracy,
  className,
}: {
  accuracy: string | null | undefined;
  className?: string;
}) {
  return (
    <Badge tone="slate" className={className}>
      {accuracyLabel(accuracy)}
    </Badge>
  );
}

const RUN_STATUS_TONES: Record<string, BadgeTone> = {
  pending: "slate",
  running: "sky",
  completed: "emerald",
  completed_with_errors: "amber",
  failed: "rose",
  cancelled: "slate",
};

export function DiscoveryRunStatusBadge({
  status,
  className,
}: {
  status: string | null | undefined;
  className?: string;
}) {
  return (
    <Badge tone={RUN_STATUS_TONES[status ?? ""] ?? "slate"} className={className}>
      {discoveryRunStatusLabel(status)}
    </Badge>
  );
}

const STEP_STATUS_TONES: Record<string, BadgeTone> = {
  pending: "slate",
  running: "sky",
  completed: "emerald",
  failed: "rose",
  skipped: "slate",
};

export function DiscoveryStepStatusBadge({
  status,
  className,
}: {
  status: string | null | undefined;
  className?: string;
}) {
  return (
    <Badge tone={STEP_STATUS_TONES[status ?? ""] ?? "slate"} className={className}>
      {runStepStatusLabel(status)}
    </Badge>
  );
}

const ENRICHMENT_JOB_STATUS_TONES: Record<string, BadgeTone> = {
  pending: "slate",
  running: "sky",
  completed: "emerald",
  failed: "rose",
  cancelled: "slate",
};

export function EnrichmentJobStatusBadge({
  status,
  className,
}: {
  status: string | null | undefined;
  className?: string;
}) {
  return (
    <Badge tone={ENRICHMENT_JOB_STATUS_TONES[status ?? ""] ?? "slate"} className={className}>
      {enrichmentJobStatusLabel(status)}
    </Badge>
  );
}

const ENRICHMENT_STATUS_TONES: Record<string, BadgeTone> = {
  source_ingested: "slate",
  website_enriched: "emerald",
  website_needs_review: "amber",
  website_failed: "rose",
  website_skipped_no_website: "slate",
  website_skipped_limit: "slate",
  website_cancelled: "slate",
};

export function EnrichmentStatusBadge({
  status,
  className,
}: {
  status: string | null | undefined;
  className?: string;
}) {
  return (
    <Badge tone={ENRICHMENT_STATUS_TONES[status ?? ""] ?? "slate"} className={className}>
      {enrichmentStatusLabel(status)}
    </Badge>
  );
}
