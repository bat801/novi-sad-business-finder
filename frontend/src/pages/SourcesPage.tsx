import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Building2, Database, ExternalLink, Info, MapPin } from "lucide-react";
import { apiFetch, getErrorMessage } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { SourceRead } from "@/types";
import { Badge } from "@/components/ui/Badge";
import { buttonClassName } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { ReliabilityBadge, SourceTypeBadge } from "@/components/StatusBadges";
import { Banner, EmptyState, ErrorState, LoadingState } from "@/components/States";

const RELIABILITY_NOTES: Record<string, string> = {
  high: "Authoritative public registry, official website or manual review by you.",
  medium: "Curated public directory or structured open data that still needs cross-checking.",
  low: "Unverified lead or test-only fixture; treat with caution or ignore.",
};

export function SourcesPage() {
  const sourcesQuery = useQuery({
    queryKey: ["sources"],
    queryFn: () => apiFetch<SourceRead[]>("/sources"),
  });

  const renderBody = () => {
    if (sourcesQuery.isPending) {
      return <LoadingState label="Loading sources…" />;
    }
    if (sourcesQuery.isError) {
      return (
        <ErrorState
          message={getErrorMessage(sourcesQuery.error)}
          onRetry={() => void sourcesQuery.refetch()}
        />
      );
    }
    const sources = sourcesQuery.data;
    if (sources.length === 0) {
      return (
        <EmptyState
          icon={<Database className="h-5 w-5" />}
          title="No sources configured"
          description="Source definitions are seeded automatically when the backend starts."
        />
      );
    }
    return (
      <div className="grid gap-4 md:grid-cols-2">
        {sources.map((source) => (
          <Card key={source.id} className="flex flex-col">
            <CardHeader>
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <CardTitle className="text-lg">{source.name}</CardTitle>
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                    <SourceTypeBadge type={source.source_type} />
                    <ReliabilityBadge level={source.reliability_level} />
                  </div>
                </div>
                <Badge tone={source.company_count > 0 ? "sky" : "slate"}>
                  <Building2 className="h-3 w-3" />
                  {source.company_count} {source.company_count === 1 ? "company" : "companies"}
                </Badge>
              </div>
              {source.description && (
                <CardDescription className="pt-1">{source.description}</CardDescription>
              )}
            </CardHeader>
            <CardContent className="mt-auto space-y-3 text-xs text-muted-foreground">
              {source.reliability_level && RELIABILITY_NOTES[source.reliability_level] && (
                <p>{RELIABILITY_NOTES[source.reliability_level]}</p>
              )}
              <div className="flex flex-wrap items-center gap-3">
                {source.source_url && (
                  <a
                    href={source.source_url}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="inline-flex items-center gap-1 text-primary hover:underline"
                  >
                    Source website
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
                {source.terms_url && (
                  <a
                    href={source.terms_url}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="inline-flex items-center gap-1 text-primary hover:underline"
                  >
                    Terms / license
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
                <Link
                  to={`/companies?source_id=${source.id}`}
                  className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
                >
                  View companies from this source
                </Link>
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
    );
  };

  const totalCompanies = (sourcesQuery.data ?? []).reduce(
    (sum, source) => sum + source.company_count,
    0,
  );

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Sources</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Catalog of where company records and contacts can come from, with reliability levels and
          provenance counts. Today is {formatDate(new Date().toISOString())} (UTC).
        </p>
      </div>

      <Banner tone="info" title="Public, permitted sources only">
        <p>
          Every company keeps a source link (source, URL, optional record id and raw metadata).
          Attribution totals are shown per source: currently {totalCompanies} company-source{" "}
          {totalCompanies === 1 ? "link" : "links"} across the workspace.
        </p>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-5">
          <li>
            <strong>OpenStreetMap (Overpass):</strong> automated discovery is available in the
            Discovery center through public Overpass endpoints with polite rate limits and retries.
          </li>
          <li>
            <strong>APR registry:</strong> automated discovery uses the official keyless monthly
            JSON open-data snapshot; the app never scrapes the registry website. Loading arbitrary
            public exports is planned for the CSV/JSON import workflow (Phase 6).
          </li>
          <li>
            <strong>Public business directory:</strong> placeholder adapter only; nothing is scraped
            or contacted until a permitted directory source is configured.
          </li>
          <li>
            <strong>Official websites:</strong> website crawling and contact extraction arrive in
            Phase 4 and respect robots.txt and safety checks.
          </li>
          <li>
            <strong>Manual entry:</strong> records you add in the UI or edit by hand have the
            highest provenance; edits are tracked in verification history.
          </li>
          <li>
            <strong>Test fixture:</strong> synthetic companies used only by automated tests and
            explicitly enabled E2E runs (<code>ENABLE_FIXTURE_SOURCE=true</code>), never real
            business data.
          </li>
        </ul>
      </Banner>

      {renderBody()}

      {sourcesQuery.isSuccess && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card px-4 py-3 text-xs text-muted-foreground">
          <span className="inline-flex items-center gap-1.5">
            <Info className="h-3.5 w-3.5" />
            Reliability badges describe the expected trust in a source, not that every record from
            it has been verified.
          </span>
          <div className="flex flex-wrap items-center gap-2">
            <Link to="/discovery" className={buttonClassName({ size: "sm", variant: "outline" })}>
              <MapPin className="h-3.5 w-3.5" />
              Open discovery center
            </Link>
            <Link to="/companies" className={buttonClassName({ size: "sm", variant: "outline" })}>
              <Building2 className="h-3.5 w-3.5" />
              Open directory
            </Link>
          </div>
        </div>
      )}
    </div>
  );
}
