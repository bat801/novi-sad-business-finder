import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Check,
  Database,
  ExternalLink,
  Info,
  Loader2,
  MapPin,
  Play,
  RefreshCw,
  RotateCcw,
  Sparkles,
  X,
} from "lucide-react";
import { apiFetch, getErrorMessage } from "@/lib/api";
import { invalidateCompanyQueries } from "@/lib/cache";
import { cn } from "@/lib/cn";
import {
  GEOGRAPHIC_SCOPE_LABELS,
  categoryLabel,
  formatDateTime,
} from "@/lib/format";
import type {
  Category,
  DiscoveryRunCreatePayload,
  DiscoveryRunDetail,
  DiscoveryRunSummary,
  DiscoverySourceRead,
  DiscoveredCompanyRead,
  Page,
} from "@/types";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { Field, Select, TextInput } from "@/components/ui/Form";
import { Pagination } from "@/components/Pagination";
import {
  CategoryBadge,
  DiscoveryRunStatusBadge,
  DiscoveryStepStatusBadge,
  EnrichmentStatusBadge,
  QualityBadge,
  SourceTypeBadge,
  VerificationBadge,
} from "@/components/StatusBadges";
import { Banner, EmptyState, ErrorBanner, ErrorState, LoadingState } from "@/components/States";

const TARGET_CATEGORIES: Array<{ value: "it" | "logistics"; label: string }> = [
  { value: "it", label: "IT — software & services" },
  { value: "logistics", label: "Transportation & logistics" },
];

const RUN_PAGE_SIZE = 10;
const RUN_POLL_INTERVAL_MS = 3000;
const DETAIL_POLL_INTERVAL_MS = 1500;

const RUN_STATUS_TABS: Array<{ value: string; label: string }> = [
  { value: "all", label: "All statuses" },
  { value: "pending", label: "Queued" },
  { value: "running", label: "Running" },
  { value: "completed", label: "Completed" },
  { value: "completed_with_errors", label: "Completed with errors" },
  { value: "failed", label: "Failed" },
  { value: "cancelled", label: "Cancelled" },
];

function isRunActive(status: string): boolean {
  return status === "pending" || status === "running";
}

function runsUrl(statusFilter: string, page: number): string {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(RUN_PAGE_SIZE),
  });
  if (statusFilter !== "all") {
    params.set("status", statusFilter);
  }
  return `/discovery/runs?${params.toString()}`;
}

interface RunDetailPanelProps {
  run: DiscoveryRunDetail;
  sourceNames: Record<string, string>;
  retryPending: boolean;
  cancelPending: boolean;
  onRetry: (runId: number) => void;
  onCancel: (runId: number) => void;
}

function RunDetailPanel({
  run,
  sourceNames,
  retryPending,
  cancelPending,
  onRetry,
  onCancel,
}: RunDetailPanelProps) {
  const progress = run.progress ?? {};
  const totalSources =
    progress.total_sources ??
    Math.max(run.steps.length, run.selected_sources.length || 0);
  const completedSources = progress.completed_sources ?? 0;
  const failedSources = progress.failed_sources ?? 0;
  const processedSources = progress.processed_sources ?? completedSources + failedSources;
  const percent = totalSources > 0 ? Math.min(100, Math.round((processedSources / totalSources) * 100)) : 0;

  const scope = run.options?.geographic_scope;
  const maxRecords = run.options?.max_records_per_source;
  const warnings = progress.warnings ?? [];
  const errors = progress.errors ?? [];

  const enrichmentEnabled = Boolean(progress.enrichment_enabled ?? run.options?.enrich_websites);
  const enrichmentTotal = progress.enrichment_total ?? 0;
  const enrichmentProcessed = progress.enrichment_processed ?? 0;
  const enrichmentCompleted = progress.enrichment_completed ?? 0;
  const enrichmentNeedsReview = progress.enrichment_needs_review ?? 0;
  const enrichmentFailed = progress.enrichment_failed ?? 0;
  const enrichmentSkipped = progress.enrichment_skipped ?? 0;
  const enrichmentPercent =
    enrichmentTotal > 0
      ? Math.min(100, Math.round((enrichmentProcessed / enrichmentTotal) * 100))
      : 0;

  return (
    <Card>
      <CardHeader className="gap-3">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <CardTitle>{run.run_name}</CardTitle>
              <DiscoveryRunStatusBadge status={run.status} />
              <span className="text-xs text-muted-foreground">Run #{run.id}</span>
            </div>
            <CardDescription className="mt-1">
              {run.target_city}
              {scope ? ` · ${GEOGRAPHIC_SCOPE_LABELS[scope] ?? scope}` : ""}
              {maxRecords ? ` · max ${maxRecords} records per source` : ""}
              {" · website enrichment "}
              {enrichmentEnabled ? "on" : "off"}
              {" · "}
              {run.selected_categories.map((category) => categoryLabel(category)).join(" + ")}
            </CardDescription>
            <p className="mt-1 text-xs text-muted-foreground">
              Sources:{" "}
              {run.selected_sources
                .map((sourceId) => sourceNames[sourceId] ?? sourceId)
                .join(", ")}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {run.can_retry && (
              <Button
                variant="outline"
                size="sm"
                loading={retryPending}
                onClick={() => onRetry(run.id)}
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Retry failed sources
              </Button>
            )}
            {run.can_cancel && (
              <Button
                variant="outline"
                size="sm"
                loading={cancelPending}
                onClick={() => onCancel(run.id)}
              >
                <X className="h-3.5 w-3.5" />
                Cancel run
              </Button>
            )}
          </div>
        </div>

        <div className="flex flex-wrap gap-x-5 gap-y-1 text-[11px] text-muted-foreground">
          <span>Created {formatDateTime(run.created_at)}</span>
          <span>Started {formatDateTime(run.started_at)}</span>
          <span>Completed {formatDateTime(run.completed_at)}</span>
        </div>
      </CardHeader>
      <CardContent className="space-y-5">
        {run.error_summary && (
          <Banner
            tone={run.status === "failed" ? "danger" : "warning"}
            title="Run finished with source errors"
          >
            {run.error_summary}
          </Banner>
        )}

        {run.cancel_requested && run.status === "running" && (
          <Banner tone="info" title="Cancellation requested">
            The worker will stop after the current record and mark unfinished sources as skipped.
          </Banner>
        )}

        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-medium text-foreground">
              Progress: {processedSources} of {totalSources} sources processed
            </span>
            <span className="text-muted-foreground">{percent}%</span>
          </div>
          <div
            className="h-2 w-full overflow-hidden rounded-full bg-muted"
            role="progressbar"
            aria-label="Discovery run progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={percent}
          >
            <div
              className={cn(
                "h-full rounded-full transition-all",
                run.status === "failed"
                  ? "bg-rose-500"
                  : run.status === "completed_with_errors"
                    ? "bg-amber-500"
                    : "bg-primary",
              )}
              style={{ width: `${percent}%` }}
            />
          </div>
          {progress.message && <p className="text-xs text-muted-foreground">{progress.message}</p>}
          {progress.current_source && run.status === "running" && (
            <p className="text-xs text-muted-foreground">
              Current source: {progress.current_source}
            </p>
          )}
        </div>

        {enrichmentEnabled && (
          <div className="space-y-2 rounded-lg border border-border bg-muted/20 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="font-medium text-foreground">
                Website enrichment: {enrichmentProcessed} of {enrichmentTotal} companies
                processed
              </span>
              <span className="text-muted-foreground">{enrichmentPercent}%</span>
            </div>
            <div
              className="h-1.5 w-full overflow-hidden rounded-full bg-muted"
              role="progressbar"
              aria-label="Website enrichment progress"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={enrichmentPercent}
            >
              <div
                className={cn(
                  "h-full rounded-full transition-all",
                  enrichmentFailed > 0 ? "bg-amber-500" : "bg-teal-500",
                )}
                style={{ width: `${enrichmentPercent}%` }}
              />
            </div>
            <div className="flex flex-wrap gap-1.5">
              <Badge tone={enrichmentCompleted > 0 ? "emerald" : "slate"}>
                {enrichmentCompleted} enriched
              </Badge>
              <Badge tone={enrichmentNeedsReview > 0 ? "amber" : "slate"}>
                {enrichmentNeedsReview} need review
              </Badge>
              <Badge tone={enrichmentFailed > 0 ? "rose" : "slate"}>
                {enrichmentFailed} failed
              </Badge>
              <Badge tone="slate">{enrichmentSkipped} skipped</Badge>
            </div>
            {progress.current_enrichment && run.status === "running" && (
              <p className="text-xs text-muted-foreground">
                Current website: {progress.current_enrichment}
              </p>
            )}
          </div>
        )}

        <div className="flex flex-wrap gap-2 text-xs">
          <Badge tone="sky">{run.discovered_count} discovered</Badge>
          <Badge tone="emerald">{run.new_company_count} new</Badge>
          <Badge tone="indigo">{run.updated_company_count} updated</Badge>
          <Badge tone={run.duplicate_count > 0 ? "amber" : "slate"}>
            {run.duplicate_count} duplicate {run.duplicate_count === 1 ? "flag" : "flags"}
          </Badge>
          <Badge tone="slate">{run.ignored_count} ignored</Badge>
          <Badge tone={run.failed_count > 0 ? "rose" : "slate"}>{run.failed_count} failed</Badge>
        </div>

        {warnings.length > 0 && (
          <div className="rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-900">
            <p className="flex items-center gap-1.5 font-medium">
              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
              Warnings
            </p>
            <ul className="mt-1 list-disc space-y-0.5 pl-5">
              {warnings.map((warning, index) => (
                <li key={`${index}-${warning}`}>{warning}</li>
              ))}
            </ul>
          </div>
        )}
        {errors.length > 0 && (
          <div className="rounded-lg border border-rose-200 bg-rose-50/70 px-3 py-2 text-xs text-rose-900">
            <p className="flex items-center gap-1.5 font-medium">
              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
              Errors
            </p>
            <ul className="mt-1 list-disc space-y-0.5 pl-5">
              {errors.map((message, index) => (
                <li key={`${index}-${message}`}>{message}</li>
              ))}
            </ul>
          </div>
        )}

        <div>
          <h3 className="mb-2 text-sm font-semibold">Per-source steps</h3>
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="w-full min-w-[820px] text-left text-sm">
              <thead className="bg-muted/50 text-[11px] uppercase tracking-wide text-muted-foreground">
                <tr>
                  <th className="px-3 py-2 font-medium">Source</th>
                  <th className="px-3 py-2 font-medium">Status</th>
                  <th className="px-3 py-2 font-medium">Attempts</th>
                  <th className="px-3 py-2 font-medium">Discovered</th>
                  <th className="px-3 py-2 font-medium">New</th>
                  <th className="px-3 py-2 font-medium">Updated</th>
                  <th className="px-3 py-2 font-medium">Duplicates</th>
                  <th className="px-3 py-2 font-medium">Ignored</th>
                  <th className="px-3 py-2 font-medium">Failed</th>
                </tr>
              </thead>
              <tbody>
                {run.steps.map((step) => (
                  <tr key={step.id} className="border-t border-border/70 align-top">
                    <td className="px-3 py-2.5">
                      <p className="font-medium text-foreground">
                        {step.display_name ?? step.source_name}
                      </p>
                      {step.adapter_id && (
                        <p className="text-[11px] text-muted-foreground">{step.adapter_id}</p>
                      )}
                      {step.error_message && (
                        <p className="mt-1 max-w-xs break-words text-xs text-rose-700">
                          {step.error_message}
                        </p>
                      )}
                    </td>
                    <td className="px-3 py-2.5">
                      <DiscoveryStepStatusBadge status={step.status} />
                    </td>
                    <td className="px-3 py-2.5 tabular-nums">{step.attempts}</td>
                    <td className="px-3 py-2.5 tabular-nums">{step.discovered_count}</td>
                    <td className="px-3 py-2.5 tabular-nums">{step.new_count}</td>
                    <td className="px-3 py-2.5 tabular-nums">{step.updated_count}</td>
                    <td className="px-3 py-2.5 tabular-nums">{step.duplicate_count}</td>
                    <td className="px-3 py-2.5 tabular-nums">{step.ignored_count}</td>
                    <td
                      className={cn(
                        "px-3 py-2.5 tabular-nums",
                        step.failed_count > 0 && "font-medium text-rose-700",
                      )}
                    >
                      {step.failed_count}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div>
          <h3 className="mb-2 text-sm font-semibold">
            Companies touched ({run.companies.length})
          </h3>
          {run.companies.length === 0 ? (
            <p className="rounded-lg border border-dashed border-border px-4 py-6 text-center text-sm text-muted-foreground">
              No companies have been linked to this run yet.
            </p>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-border">
              <table className="w-full min-w-[720px] text-left text-sm">
                <thead className="bg-muted/50 text-[11px] uppercase tracking-wide text-muted-foreground">
                  <tr>
                    <th className="px-3 py-2 font-medium">Company</th>
                    <th className="px-3 py-2 font-medium">Category</th>
                    <th className="px-3 py-2 font-medium">City</th>
                    <th className="px-3 py-2 font-medium">Quality</th>
                    <th className="px-3 py-2 font-medium">Verification</th>
                    <th className="px-3 py-2 font-medium">Website</th>
                    <th className="px-3 py-2 font-medium">Enrichment</th>
                  </tr>
                </thead>
                <tbody>
                  {run.companies.map((company) => (
                    <CompanyRow key={company.company_id} company={company} />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

function CompanyRow({ company }: { company: DiscoveredCompanyRead }) {
  return (
    <tr className="border-t border-border/70 align-top">
      <td className="px-3 py-2.5">
        <div className="flex flex-wrap items-center gap-1.5">
          <Link
            to={`/companies/${company.company_id}`}
            className="font-medium text-primary hover:underline"
          >
            {company.name}
          </Link>
          <Badge tone={company.is_new ? "emerald" : "slate"}>
            {company.is_new ? "New" : "Updated"}
          </Badge>
          {company.needs_review && <Badge tone="amber">Needs review</Badge>}
        </div>
        <p className="mt-0.5 text-[11px] text-muted-foreground">#{company.company_id}</p>
      </td>
      <td className="px-3 py-2.5">
        <CategoryBadge category={company.category} label={company.category_label} />
      </td>
      <td className="px-3 py-2.5 text-xs text-muted-foreground">{company.city}</td>
      <td className="px-3 py-2.5">
        <QualityBadge score={company.data_quality_score} />
      </td>
      <td className="px-3 py-2.5">
        <VerificationBadge status={company.verification_status} />
      </td>
      <td className="max-w-[220px] px-3 py-2.5 text-xs">
        {company.website ? (
          <a
            href={company.website}
            target="_blank"
            rel="noreferrer noopener"
            className="inline-flex items-center gap-1 break-all text-primary hover:underline"
          >
            {company.website.replace(/^https?:\/\//, "")}
            <ExternalLink className="h-3 w-3 shrink-0" />
          </a>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </td>
      <td className="max-w-[240px] px-3 py-2.5 text-xs">
        {company.enrichment_status ? (
          <div className="space-y-1">
            <EnrichmentStatusBadge status={company.enrichment_status} />
            {company.enrichment_error && (
              <p className="break-words text-[11px] text-rose-700">{company.enrichment_error}</p>
            )}
            {company.enriched_at && (
              <p className="text-[11px] text-muted-foreground">
                {formatDateTime(company.enriched_at)}
              </p>
            )}
          </div>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </td>
    </tr>
  );
}

export function DiscoveryPage() {
  const queryClient = useQueryClient();

  const [runName, setRunName] = useState("Novi Sad discovery");
  const [selectedCategories, setSelectedCategories] = useState<Category[]>(["it", "logistics"]);
  const [selectedSources, setSelectedSources] = useState<string[] | null>(null);
  const [geographicScope, setGeographicScope] = useState<"city" | "wider">("city");
  const [maxRecords, setMaxRecords] = useState("");
  const [enrichWebsites, setEnrichWebsites] = useState(true);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [mutationError, setMutationError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState("all");
  const [page, setPage] = useState(1);
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null);

  const sourcesQuery = useQuery({
    queryKey: ["discovery", "sources"],
    queryFn: () => apiFetch<DiscoverySourceRead[]>("/discovery/sources"),
    staleTime: 60_000,
  });

  useEffect(() => {
    if (selectedSources !== null || !sourcesQuery.data) {
      return;
    }
    const available = sourcesQuery.data.filter((source) => source.is_available);
    const preferred = available.filter((source) => source.adapter_id !== "fixture");
    setSelectedSources((preferred.length > 0 ? preferred : available).map((source) => source.adapter_id));
  }, [sourcesQuery.data, selectedSources]);

  const runsQuery = useQuery({
    queryKey: ["discovery", "runs", statusFilter, page],
    queryFn: () => apiFetch<Page<DiscoveryRunSummary>>(runsUrl(statusFilter, page)),
    refetchInterval: (query) => {
      const data = query.state.data;
      return data?.items?.some((run) => isRunActive(run.status))
        ? RUN_POLL_INTERVAL_MS
        : false;
    },
  });

  const detailQuery = useQuery({
    queryKey: ["discovery", "run", selectedRunId],
    queryFn: () => apiFetch<DiscoveryRunDetail>(`/discovery/runs/${selectedRunId}`),
    enabled: selectedRunId !== null,
    refetchInterval: (query) => {
      const data = query.state.data;
      return data && isRunActive(data.status) ? DETAIL_POLL_INTERVAL_MS : false;
    },
  });

  const createMutation = useMutation({
    mutationFn: (payload: DiscoveryRunCreatePayload) =>
      apiFetch<DiscoveryRunDetail>("/discovery/runs", {
        method: "POST",
        body: payload,
      }),
    onSuccess: (run) => {
      queryClient.setQueryData(["discovery", "run", run.id], run);
      setSelectedRunId(run.id);
      setPage(1);
      setNotice(`Discovery run “${run.run_name}” was created.`);
      setMutationError(null);
      void queryClient.invalidateQueries({ queryKey: ["discovery", "runs"] });
      invalidateCompanyQueries(queryClient);
    },
    onError: (error) => {
      setNotice(null);
      setMutationError(getErrorMessage(error));
    },
  });

  const retryMutation = useMutation({
    mutationFn: (runId: number) =>
      apiFetch<DiscoveryRunDetail>(`/discovery/runs/${runId}/retry`, { method: "POST" }),
    onSuccess: (run) => {
      queryClient.setQueryData(["discovery", "run", run.id], run);
      setSelectedRunId(run.id);
      setNotice(`Retrying failed sources for run #${run.id}.`);
      setMutationError(null);
      void queryClient.invalidateQueries({ queryKey: ["discovery", "runs"] });
      invalidateCompanyQueries(queryClient);
    },
    onError: (error) => {
      setNotice(null);
      setMutationError(getErrorMessage(error));
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (runId: number) =>
      apiFetch<DiscoveryRunDetail>(`/discovery/runs/${runId}/cancel`, { method: "POST" }),
    onSuccess: (run) => {
      queryClient.setQueryData(["discovery", "run", run.id], run);
      setSelectedRunId(run.id);
      setNotice(
        run.status === "cancelled"
          ? `Discovery run #${run.id} was cancelled.`
          : `Cancellation requested for discovery run #${run.id}.`,
      );
      setMutationError(null);
      void queryClient.invalidateQueries({ queryKey: ["discovery", "runs"] });
    },
    onError: (error) => {
      setNotice(null);
      setMutationError(getErrorMessage(error));
    },
  });

  const sourceNames = useMemo(() => {
    const map: Record<string, string> = {};
    for (const source of sourcesQuery.data ?? []) {
      map[source.adapter_id] = source.source_name;
    }
    return map;
  }, [sourcesQuery.data]);

  const catalog = sourcesQuery.data ?? [];
  const availableSources = catalog.filter((source) => source.is_available);
  const checkedSources = selectedSources ?? [];
  const hasAvailableSources = availableSources.length > 0;

  const toggleCategory = (category: "it" | "logistics") => {
    setSelectedCategories((current) =>
      current.includes(category)
        ? current.filter((item) => item !== category)
        : [...current, category],
    );
  };

  const toggleSource = (adapterId: string) => {
    setSelectedSources((current) => {
      const list = current ?? [];
      return list.includes(adapterId)
        ? list.filter((item) => item !== adapterId)
        : [...list, adapterId];
    });
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);
    setNotice(null);
    setMutationError(null);

    const name = runName.trim();
    if (!name) {
      setFormError("Enter a run name.");
      return;
    }
    const categories = TARGET_CATEGORIES.map((item) => item.value).filter((category) =>
      selectedCategories.includes(category),
    );
    if (categories.length === 0) {
      setFormError("Select at least one target category.");
      return;
    }
    if (checkedSources.length === 0) {
      setFormError("Select at least one available source.");
      return;
    }
    const options: DiscoveryRunCreatePayload["options"] = {
      geographic_scope: geographicScope,
      enrich_websites: enrichWebsites,
    };
    if (maxRecords.trim() !== "") {
      const parsed = Number(maxRecords);
      if (!Number.isInteger(parsed) || parsed < 1 || parsed > 5000) {
        setFormError("Max records per source must be a whole number between 1 and 5000.");
        return;
      }
      options.max_records_per_source = parsed;
    }

    createMutation.mutate({
      run_name: name,
      target_city: "Novi Sad",
      categories,
      selected_sources: checkedSources,
      options,
    });
  };

  const handleSelectRun = (runId: number) => {
    setSelectedRunId(runId);
    setMutationError(null);
  };

  const handleStatusFilterChange = (value: string) => {
    setStatusFilter(value);
    setPage(1);
  };

  const detailRun = detailQuery.data && detailQuery.data.id === selectedRunId ? detailQuery.data : null;

  const renderSourceCatalog = () => {
    if (sourcesQuery.isPending) {
      return <LoadingState label="Loading discovery sources…" />;
    }
    if (sourcesQuery.isError) {
      return (
        <ErrorState
          message={getErrorMessage(sourcesQuery.error)}
          onRetry={() => void sourcesQuery.refetch()}
        />
      );
    }
    if (catalog.length === 0) {
      return (
        <EmptyState
          icon={<Database className="h-5 w-5" />}
          title="No discovery adapters registered"
          description="The backend did not report any discovery sources."
        />
      );
    }
    return (
      <div className="grid gap-3 md:grid-cols-2">
        {catalog.map((source) => (
          <div
            key={source.adapter_id}
            className="flex flex-col rounded-lg border border-border bg-card p-4"
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="text-sm font-semibold text-foreground">{source.source_name}</p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">{source.display_name}</p>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <SourceTypeBadge type={source.source_type} />
                <Badge tone={source.is_available ? "emerald" : "slate"}>
                  {source.is_available ? "Available" : "Unavailable"}
                </Badge>
              </div>
            </div>
            <p className="mt-2 text-xs leading-5 text-muted-foreground">{source.description}</p>
            {!source.is_available && source.availability_note && (
              <p className="mt-2 rounded-md border border-amber-200 bg-amber-50/70 px-2.5 py-1.5 text-xs text-amber-900">
                {source.availability_note}
              </p>
            )}
            <details className="mt-3 text-xs text-muted-foreground">
              <summary className="cursor-pointer select-none font-medium text-foreground">
                What is collected, limits & terms
              </summary>
              <dl className="mt-2 space-y-1.5">
                <div>
                  <dt className="font-medium text-foreground">What is collected</dt>
                  <dd>{source.what_collected}</dd>
                </div>
                <div>
                  <dt className="font-medium text-foreground">Origin</dt>
                  <dd>{source.origin}</dd>
                </div>
                <div>
                  <dt className="font-medium text-foreground">Access requirements</dt>
                  <dd>{source.access_requirements}</dd>
                </div>
                <div>
                  <dt className="font-medium text-foreground">Limitations</dt>
                  <dd>{source.limitations}</dd>
                </div>
                <div>
                  <dt className="font-medium text-foreground">Rate limits</dt>
                  <dd>{source.rate_limits}</dd>
                </div>
              </dl>
              <div className="mt-2 flex flex-wrap items-center gap-3">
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
              </div>
            </details>
          </div>
        ))}
      </div>
    );
  };

  const renderRuns = () => {
    if (runsQuery.isPending) {
      return <LoadingState label="Loading discovery runs…" />;
    }
    if (runsQuery.isError) {
      return (
        <ErrorState
          message={getErrorMessage(runsQuery.error)}
          onRetry={() => void runsQuery.refetch()}
        />
      );
    }
    const runsPage = runsQuery.data;
    if (!runsPage || runsPage.items.length === 0) {
      return (
        <EmptyState
          icon={<Sparkles className="h-5 w-5" />}
          title={
            statusFilter === "all"
              ? "No discovery runs yet"
              : "No discovery runs match this status"
          }
          description={
            statusFilter === "all"
              ? "Start a run to collect companies from free public sources such as OpenStreetMap and APR."
              : "Try another status filter to see other runs."
          }
        />
      );
    }
    return (
      <div className="space-y-3">
        <div className="space-y-2">
          {runsPage.items.map((run) => {
            const active = isRunActive(run.status);
            const selected = run.id === selectedRunId;
            return (
              <button
                key={run.id}
                type="button"
                aria-pressed={selected}
                onClick={() => handleSelectRun(run.id)}
                className={cn(
                  "w-full rounded-lg border p-3 text-left transition",
                  selected
                    ? "border-primary/50 bg-accent/60 shadow-sm"
                    : "border-border bg-card hover:bg-muted/40",
                )}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-medium text-foreground">{run.run_name}</span>
                  <DiscoveryRunStatusBadge status={run.status} />
                  {active && (
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" aria-hidden="true" />
                  )}
                  <span className="ml-auto text-[11px] text-muted-foreground">
                    #{run.id} · {formatDateTime(run.created_at)}
                  </span>
                </div>
                <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
                  <span>{run.selected_categories.map((category) => categoryLabel(category)).join(" + ")}</span>
                  <span>
                    {run.selected_sources
                      .map((sourceId) => sourceNames[sourceId] ?? sourceId)
                      .join(", ")}
                  </span>
                </div>
                <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                  <span>{run.discovered_count} discovered</span>
                  <span>{run.new_company_count} new</span>
                  <span>{run.updated_company_count} updated</span>
                  <span>
                    {run.duplicate_count} duplicate {run.duplicate_count === 1 ? "flag" : "flags"}
                  </span>
                  {run.failed_count > 0 && (
                    <span className="font-medium text-rose-700">{run.failed_count} failed</span>
                  )}
                </div>
              </button>
            );
          })}
        </div>
        {runsPage.total > RUN_PAGE_SIZE && (
          <Pagination
            page={runsPage.page}
            pages={runsPage.pages}
            total={runsPage.total}
            pageSize={runsPage.page_size}
            onPageChange={setPage}
            pageSizeOptions={[RUN_PAGE_SIZE]}
          />
        )}
      </div>
    );
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Discovery center</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Run automated discovery against free public sources for Novi Sad, then review the
            per-source results and the companies added or updated in the directory.
          </p>
        </div>
        <Link to="/companies" className="text-xs font-medium text-primary hover:underline">
          Open company directory →
        </Link>
      </div>

      <Banner tone="info" title="Free, public and keyless sources">
        <p>
          Discovery runs use public OpenStreetMap/Overpass, the official keyless APR monthly open
          data snapshot, optional permitted directory adapters (placeholder for now) and a synthetic
          fixture source for tests. Every discovered company keeps source attribution, normalized
          contacts and duplicate flags; new records start as “Discovered”, not verified.
        </p>
      </Banner>

      {notice && (
        <Banner tone="success" onDismiss={() => setNotice(null)}>
          <span className="inline-flex items-center gap-2">
            <Check className="h-4 w-4" />
            {notice}
          </span>
        </Banner>
      )}
      {mutationError && (
        <ErrorBanner
          title="Discovery action failed"
          message={mutationError}
          onDismiss={() => setMutationError(null)}
        />
      )}

      <Card>
        <CardHeader className="flex-row items-start justify-between gap-3">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Database className="h-4 w-4 text-muted-foreground" />
              Discovery sources
            </CardTitle>
            <CardDescription>
              Registered adapters with availability, access requirements and honest limitations.
            </CardDescription>
          </div>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => void sourcesQuery.refetch()}
            aria-label="Refresh discovery sources"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </Button>
        </CardHeader>
        <CardContent>{renderSourceCatalog()}</CardContent>
      </Card>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,380px)_minmax(0,1fr)]">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <MapPin className="h-4 w-4 text-muted-foreground" />
              Start a discovery run
            </CardTitle>
            <CardDescription>
              Choose categories, sources and an optional record cap. Runs execute in the
              background via Celery.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form className="space-y-4" onSubmit={handleSubmit} noValidate>
              <Field label="Run name" htmlFor="discovery-run-name" required>
                <TextInput
                  id="discovery-run-name"
                  value={runName}
                  maxLength={200}
                  onChange={(event) => setRunName(event.target.value)}
                  placeholder="e.g. Novi Sad IT & logistics discovery"
                />
              </Field>

              <fieldset className="space-y-1.5">
                <legend className="text-xs font-medium text-foreground">Target categories</legend>
                <div className="flex flex-col gap-2 pt-1">
                  {TARGET_CATEGORIES.map((category) => (
                    <label
                      key={category.value}
                      className="flex items-center gap-2 text-sm text-foreground"
                    >
                      <input
                        type="checkbox"
                        checked={selectedCategories.includes(category.value)}
                        onChange={() => toggleCategory(category.value)}
                        className="h-4 w-4 rounded border-input text-primary focus:ring-primary"
                      />
                      {category.label}
                    </label>
                  ))}
                </div>
              </fieldset>

              <fieldset className="space-y-1.5">
                <legend className="text-xs font-medium text-foreground">Sources</legend>
                {sourcesQuery.isPending ? (
                  <p className="pt-1 text-xs text-muted-foreground">Loading sources…</p>
                ) : sourcesQuery.isError ? (
                  <p className="pt-1 text-xs text-rose-600">
                    Could not load discovery sources. Refresh the catalog above and try again.
                  </p>
                ) : availableSources.length === 0 ? (
                  <p className="pt-1 text-xs text-amber-700">
                    No discovery source is available in the current configuration.
                  </p>
                ) : (
                  <div className="space-y-2 pt-1">
                    {catalog.map((source) => {
                      const disabled = !source.is_available;
                      return (
                        <label
                          key={source.adapter_id}
                          className={cn(
                            "flex items-start gap-2 rounded-md border border-border px-2.5 py-2 text-sm",
                            disabled ? "cursor-not-allowed bg-muted/40 opacity-70" : "cursor-pointer",
                          )}
                        >
                          <input
                            type="checkbox"
                            aria-label={source.source_name}
                            checked={!disabled && checkedSources.includes(source.adapter_id)}
                            disabled={disabled}
                            onChange={() => toggleSource(source.adapter_id)}
                            className="mt-0.5 h-4 w-4 rounded border-input text-primary focus:ring-primary"
                          />
                          <span className="min-w-0">
                            <span className="block font-medium leading-5 text-foreground">
                              {source.source_name}
                            </span>
                            <span className="block text-[11px] leading-4 text-muted-foreground">
                              {source.is_available
                                ? source.display_name
                                : source.availability_note ?? "Unavailable in this configuration"}
                            </span>
                          </span>
                        </label>
                      );
                    })}
                  </div>
                )}
              </fieldset>

              <label className="flex items-start gap-2 rounded-md border border-border px-2.5 py-2 text-sm">
                <input
                  type="checkbox"
                  checked={enrichWebsites}
                  onChange={(event) => setEnrichWebsites(event.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded border-input text-primary focus:ring-primary"
                />
                <span className="min-w-0">
                  <span className="block font-medium leading-5 text-foreground">
                    Scan official company websites for contacts
                  </span>
                  <span className="block text-[11px] leading-4 text-muted-foreground">
                    Crawl only each company&apos;s own public website with robots.txt and safety
                    limits. Extracted contacts keep their source page and are never auto-verified.
                  </span>
                </span>
              </label>

              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Geographic scope" htmlFor="discovery-scope">
                  <Select
                    id="discovery-scope"
                    value={geographicScope}
                    onChange={(event) => setGeographicScope(event.target.value as "city" | "wider")}
                  >
                    <option value="city">Novi Sad only</option>
                    <option value="wider">Wider Novi Sad area</option>
                  </Select>
                </Field>
                <Field
                  label="Max records per source"
                  htmlFor="discovery-max-records"
                  hint="Optional cap from 1 to 5000."
                >
                  <TextInput
                    id="discovery-max-records"
                    type="number"
                    min={1}
                    max={5000}
                    step={1}
                    value={maxRecords}
                    onChange={(event) => setMaxRecords(event.target.value)}
                    placeholder="No limit"
                  />
                </Field>
              </div>

              <Field label="Target city" htmlFor="discovery-target-city">
                <TextInput id="discovery-target-city" value="Novi Sad" readOnly disabled />
              </Field>

              {formError && (
                <p
                  role="alert"
                  className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-800"
                >
                  {formError}
                </p>
              )}

              <Button
                type="submit"
                variant="primary"
                loading={createMutation.isPending}
                disabled={!hasAvailableSources || sourcesQuery.isPending}
                className="w-full"
              >
                <Play className="h-3.5 w-3.5" />
                Start discovery run
              </Button>
              <p className="flex items-start gap-1.5 text-[11px] leading-4 text-muted-foreground">
                <Info className="mt-0.5 h-3 w-3 shrink-0" />
                Discovery never fabricates contacts. Sources may return partial or inaccurate data;
                review duplicates and verify important records before outreach.
              </p>
            </form>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
            <div>
              <CardTitle>Discovery runs</CardTitle>
              <CardDescription>
                Newest first. Select a run to inspect per-source steps and touched companies.
              </CardDescription>
            </div>
            <div className="flex items-center gap-2">
              <label htmlFor="discovery-status-filter" className="sr-only">
                Run status filter
              </label>
              <Select
                id="discovery-status-filter"
                aria-label="Run status filter"
                value={statusFilter}
                onChange={(event) => handleStatusFilterChange(event.target.value)}
                className="w-48"
              >
                {RUN_STATUS_TABS.map((tab) => (
                  <option key={tab.value} value={tab.value}>
                    {tab.label}
                  </option>
                ))}
              </Select>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => void runsQuery.refetch()}
                aria-label="Refresh discovery runs"
              >
                <RefreshCw className="h-3.5 w-3.5" />
              </Button>
            </div>
          </CardHeader>
          <CardContent>{renderRuns()}</CardContent>
        </Card>
      </div>

      {selectedRunId !== null && (
        <section aria-label="Run detail" className="space-y-3">
          {detailQuery.isPending ? (
            <LoadingState label="Loading run details…" />
          ) : detailQuery.isError ? (
            <ErrorState
              message={getErrorMessage(detailQuery.error)}
              onRetry={() => void detailQuery.refetch()}
            />
          ) : detailRun ? (
            <RunDetailPanel
              run={detailRun}
              sourceNames={sourceNames}
              retryPending={retryMutation.isPending}
              cancelPending={cancelMutation.isPending}
              onRetry={(runId) => {
                setNotice(null);
                setMutationError(null);
                retryMutation.mutate(runId);
              }}
              onCancel={(runId) => {
                setNotice(null);
                setMutationError(null);
                cancelMutation.mutate(runId);
              }}
            />
          ) : null}
        </section>
      )}
    </div>
  );
}
