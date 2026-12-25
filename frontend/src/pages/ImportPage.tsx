import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  RefreshCw,
  Upload,
} from "lucide-react";
import { apiFetch, apiUpload, apiUrl, downloadFile, getErrorMessage } from "@/lib/api";
import { invalidateCompanyQueries, invalidateImportQueries } from "@/lib/cache";
import { cn } from "@/lib/cn";
import {
  contactTypeLabel,
  formatDateTime,
  formatPercentScore,
  humanizeFieldName,
  importActionLabel,
  importMissingFieldLabel,
  importModeLabel,
  importStatusLabel,
} from "@/lib/format";
import type {
  ImportBatchDetail,
  ImportBatchSummary,
  ImportErrorsResponse,
  ImportMode,
  ImportRow,
  ImportSummary,
  Page,
} from "@/types";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { Select } from "@/components/ui/Form";
import { Banner, EmptyState, ErrorBanner, ErrorState, LoadingState } from "@/components/States";

interface TargetField {
  name: string;
  label: string;
  required?: boolean;
}

const TARGET_FIELDS: TargetField[] = [
  { name: "name", label: "Company name", required: true },
  { name: "category", label: "Category" },
  { name: "description", label: "Description" },
  { name: "website", label: "Website" },
  { name: "address", label: "Address" },
  { name: "city", label: "City" },
  { name: "registration_number", label: "Registration number" },
  { name: "tax_number", label: "Tax number" },
  { name: "latitude", label: "Latitude" },
  { name: "longitude", label: "Longitude" },
  { name: "location_accuracy", label: "Location accuracy" },
  { name: "email", label: "Primary email" },
  { name: "emails", label: "Additional emails" },
  { name: "phone", label: "Primary phone" },
  { name: "phones", label: "Additional phones" },
  { name: "linkedin", label: "LinkedIn URL" },
  { name: "facebook", label: "Facebook URL" },
  { name: "instagram", label: "Instagram URL" },
  { name: "source_url", label: "Source URL" },
  { name: "source_record_id", label: "Source record ID" },
];

const MISSING_FIELD_ORDER = ["website", "email", "phone", "address", "coordinates"];

const ACTION_TONES: Record<string, BadgeTone> = {
  create: "emerald",
  update: "sky",
  skip: "amber",
  invalid: "rose",
  failed: "rose",
};

type RowFilter = "all" | "create" | "update" | "skip" | "invalid" | "failed" | "attention";

const ROW_FILTERS: Array<{ value: RowFilter; label: string }> = [
  { value: "all", label: "All rows" },
  { value: "create", label: "Create" },
  { value: "update", label: "Update" },
  { value: "skip", label: "Skip" },
  { value: "invalid", label: "Invalid" },
  { value: "failed", label: "Failed" },
  { value: "attention", label: "Needs attention" },
];

function normalizeMapping(
  mapping: Record<string, string | null | undefined>,
): Record<string, string | null> {
  const result: Record<string, string | null> = {};
  for (const field of TARGET_FIELDS) {
    const value = mapping[field.name];
    result[field.name] = value && value.trim() ? value : null;
  }
  return result;
}

function formatChangeValue(value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "вЂ”";
  }
  if (typeof value === "object") {
    return JSON.stringify(value);
  }
  return String(value);
}

function SummaryGrid({ summary }: { summary: ImportSummary }) {
  const items = [
    { label: "Rows", value: summary.total_rows, tone: "slate" as BadgeTone },
    { label: "Create", value: summary.create_count, tone: "emerald" as BadgeTone },
    { label: "Update", value: summary.update_count, tone: "sky" as BadgeTone },
    { label: "Skip", value: summary.skip_count, tone: "amber" as BadgeTone },
    { label: "Invalid", value: summary.invalid_count, tone: "rose" as BadgeTone },
    { label: "Failed", value: summary.failed_count, tone: "rose" as BadgeTone },
    { label: "Duplicates", value: summary.duplicate_count, tone: "violet" as BadgeTone },
    { label: "Warnings", value: summary.warning_count, tone: "amber" as BadgeTone },
  ];
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      {items.map((item) => (
        <div
          key={item.label}
          className="rounded-lg border border-border bg-card px-3 py-2 shadow-sm"
          data-testid={`import-summary-${item.label.toLowerCase()}`}
        >
          <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
            {item.label}
          </p>
          <p className="mt-0.5 text-xl font-semibold tabular-nums text-foreground">{item.value}</p>
        </div>
      ))}
    </div>
  );
}

function MissingFieldSummary({ summary }: { summary: ImportSummary }) {
  const missing = summary.missing_fields ?? {};
  const ordered = MISSING_FIELD_ORDER.filter((field) => (missing[field] ?? 0) > 0);
  const extras = Object.keys(missing).filter(
    (field) => !MISSING_FIELD_ORDER.includes(field) && (missing[field] ?? 0) > 0,
  );
  const entries = [...ordered, ...extras];
  return (
    <div className="rounded-lg border border-border bg-muted/30 px-3 py-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold text-foreground">Missing key fields</span>
        {entries.length === 0 ? (
          <span className="text-xs text-muted-foreground">
            No key fields are missing across the evaluated rows.
          </span>
        ) : (
          <>
            {entries.map((field) => (
              <Badge key={field} tone="amber">
                {importMissingFieldLabel(field)}: {missing[field]} row(s)
              </Badge>
            ))}
            <span className="text-xs text-muted-foreground">
              {summary.rows_with_missing_fields ?? 0} row(s) with at least one missing field
            </span>
          </>
        )}
      </div>
    </div>
  );
}

function RowDetails({ row }: { row: ImportRow }) {
  return (
    <div className="space-y-1.5 text-xs">
      {row.reason && <p className="text-foreground">{row.reason}</p>}
      {row.matched_company_id !== null && (
        <p className="text-muted-foreground">
          Matched:{" "}
          <Link
            to={`/companies/${row.matched_company_id}`}
            className="font-medium text-primary hover:underline"
          >
            #{row.matched_company_id}
            {row.matched_company_name ? ` ${row.matched_company_name}` : ""}
          </Link>
          {row.match_type ? ` (${row.match_type})` : ""}
        </p>
      )}
      {row.duplicate_row_number !== null && (
        <p className="text-muted-foreground">Duplicate of row {row.duplicate_row_number}</p>
      )}
      {row.duplicate_matches.length > 0 && (
        <ul className="space-y-1">
          {row.duplicate_matches.map((match, index) => (
            <li
              key={`${match.match_type}-${match.company_id ?? match.row_number ?? index}`}
              className="rounded border border-violet-200 bg-violet-50/70 px-2 py-1 text-violet-900"
            >
              <span className="font-medium">
                {match.source === "within_file"
                  ? `Row ${match.row_number ?? "?"}`
                  : `Company #${match.company_id ?? "?"}`}
              </span>{" "}
              {match.name}
              <span className="text-violet-700">
                {" "}
                В· {match.match_type} В· {formatPercentScore(match.score)}
                {match.auto_merge ? " В· auto-match" : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
      {row.errors.length > 0 && (
        <ul className="space-y-0.5 text-rose-700">
          {row.errors.map((error, index) => (
            <li key={`${error.field}-${index}`}>
              <span className="font-medium">{humanizeFieldName(error.field)}:</span> {error.message}
            </li>
          ))}
        </ul>
      )}
      {row.warnings.length > 0 && (
        <ul className="space-y-0.5 text-amber-800">
          {row.warnings.map((warning, index) => (
            <li key={`warning-${index}`}>{warning}</li>
          ))}
        </ul>
      )}
      {row.changes.length > 0 && (
        <ul className="space-y-0.5 text-muted-foreground">
          {row.changes.map((change, index) => (
            <li key={`${change.field}-${index}`}>
              <span className="font-medium text-foreground">
                {humanizeFieldName(change.field)}
              </span>
              : {formatChangeValue(change.old)} в†’ {formatChangeValue(change.new)}
            </li>
          ))}
        </ul>
      )}
      {row.contacts_to_add.length > 0 && (
        <p className="text-muted-foreground">
          <span className="font-medium text-foreground">Contacts to add:</span>{" "}
          {row.contacts_to_add
            .map((contact) => `${contactTypeLabel(contact.contact_type)} ${contact.value}`)
            .join(", ")}
        </p>
      )}
      {row.missing_fields.length > 0 && (
        <div className="flex flex-wrap gap-1 xl:hidden">
          {row.missing_fields.map((field) => (
            <Badge key={field} tone="amber">
              {importMissingFieldLabel(field)}
            </Badge>
          ))}
        </div>
      )}
    </div>
  );
}

function RowActionBadge({ row }: { row: ImportRow }) {
  return (
    <div className="space-y-1.5">
      <Badge tone={ACTION_TONES[row.action] ?? "slate"}>{importActionLabel(row.action)}</Badge>
      {row.action === "create" && row.company_id !== undefined && row.company_id !== null && (
        <div>
          <Link
            to={`/companies/${row.company_id}`}
            className="text-xs font-medium text-primary hover:underline"
          >
            Company #{row.company_id}
          </Link>
        </div>
      )}
      {row.action === "update" && row.company_id !== undefined && row.company_id !== null && (
        <div>
          <Link
            to={`/companies/${row.company_id}`}
            className="text-xs font-medium text-primary hover:underline"
          >
            Company #{row.company_id}
          </Link>
        </div>
      )}
    </div>
  );
}

interface UploadVariables {
  file: File;
  mode: ImportMode;
}

interface PatchVariables {
  batchId: number;
  mapping: Record<string, string | null>;
  mode: ImportMode;
}

export function ImportPage() {
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [uploadMode, setUploadMode] = useState<ImportMode>("create_or_merge");
  const [selectedBatchId, setSelectedBatchId] = useState<number | null>(null);
  const [mappingDraft, setMappingDraft] = useState<Record<string, string | null>>({});
  const [modeDraft, setModeDraft] = useState<ImportMode>("create_or_merge");
  const [rowFilter, setRowFilter] = useState<RowFilter>("all");
  const [includeWarnings, setIncludeWarnings] = useState(true);
  const [showJsonReport, setShowJsonReport] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [reportError, setReportError] = useState<string | null>(null);

  const importsQuery = useQuery({
    queryKey: ["imports"],
    queryFn: () => apiFetch<Page<ImportBatchSummary>>("/imports?page_size=20"),
  });

  const detailQuery = useQuery({
    queryKey: ["import", selectedBatchId],
    queryFn: () => apiFetch<ImportBatchDetail>(`/imports/${selectedBatchId}`),
    enabled: selectedBatchId !== null,
    staleTime: 30_000,
  });

  const previewMutation = useMutation({
    mutationFn: async ({ file: selectedFile, mode }: UploadVariables) => {
      const formData = new FormData();
      formData.append("file", selectedFile);
      formData.append("mode", mode);
      return apiUpload<ImportBatchDetail>("/imports/preview", formData);
    },
    onSuccess: (detail) => {
      setNotice("Preview ready. Review the mapping and rows below, then commit when satisfied.");
      setActionError(null);
      setReportError(null);
      setShowJsonReport(false);
      queryClient.setQueryData(["import", detail.id], detail);
      setSelectedBatchId(detail.id);
      invalidateImportQueries(queryClient);
    },
    onError: (error) => {
      setNotice(null);
      setActionError(getErrorMessage(error));
    },
  });

  const patchMutation = useMutation({
    mutationFn: ({ batchId, mapping, mode }: PatchVariables) =>
      apiFetch<ImportBatchDetail>(`/imports/${batchId}`, {
        method: "PATCH",
        body: { mapping, mode },
      }),
    onSuccess: (detail) => {
      setNotice("Mapping updated. Preview re-evaluated against the current data.");
      setActionError(null);
      queryClient.setQueryData(["import", detail.id], detail);
      invalidateImportQueries(queryClient);
    },
    onError: (error) => {
      setNotice(null);
      setActionError(getErrorMessage(error));
    },
  });

  const commitMutation = useMutation({
    mutationFn: (batchId: number) =>
      apiFetch<ImportBatchDetail>(`/imports/${batchId}/commit`, { method: "POST" }),
    onSuccess: (detail) => {
      const summary = detail.result?.summary ?? detail.preview?.summary;
      setNotice(
        `Import committed: ${summary?.create_count ?? detail.create_count} created, ` +
          `${summary?.update_count ?? detail.update_count} updated, ` +
          `${summary?.skip_count ?? detail.skip_count} skipped, ` +
          `${summary?.invalid_count ?? detail.invalid_count} invalid, ` +
          `${summary?.failed_count ?? detail.failed_count} failed.`,
      );
      setActionError(null);
      queryClient.setQueryData(["import", detail.id], detail);
      invalidateImportQueries(queryClient);
      invalidateCompanyQueries(queryClient);
    },
    onError: (error) => {
      setNotice(null);
      setActionError(getErrorMessage(error));
    },
  });

  const activeDetail =
    detailQuery.data && detailQuery.data.id === selectedBatchId
      ? detailQuery.data
      : previewMutation.data && previewMutation.data.id === selectedBatchId
        ? previewMutation.data
        : null;

  const detailLoadError =
    detailQuery.isError && detailQuery.data?.id !== selectedBatchId
      ? getErrorMessage(detailQuery.error)
      : null;

  const isCommitted = activeDetail?.status === "committed";

  const errorsQuery = useQuery({
    queryKey: [
      "import-errors",
      activeDetail?.id,
      activeDetail?.status,
      activeDetail?.updated_at,
      includeWarnings,
    ],
    queryFn: () =>
      apiFetch<ImportErrorsResponse>(
        `/imports/${activeDetail?.id}/errors?include_warnings=${includeWarnings}`,
      ),
    enabled: showJsonReport && activeDetail !== null,
  });

  useEffect(() => {
    if (!activeDetail) {
      return;
    }
    setMappingDraft(normalizeMapping(activeDetail.mapping ?? {}));
    setModeDraft(activeDetail.mode === "create_only" ? "create_only" : "create_or_merge");
    setRowFilter("all");
    setShowJsonReport(false);
    setReportError(null);
    // Reset drafts only when a different batch or revision is loaded.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeDetail?.id, activeDetail?.updated_at, activeDetail?.status]);

  const handleUpload = (event: FormEvent) => {
    event.preventDefault();
    setNotice(null);
    setActionError(null);
    if (!file) {
      setActionError("Choose a CSV, JSON or XLSX file to preview.");
      return;
    }
    previewMutation.mutate({ file, mode: uploadMode });
  };

  const handleSelectBatch = (batchId: number) => {
    setNotice(null);
    setActionError(null);
    setReportError(null);
    setShowJsonReport(false);
    setSelectedBatchId(batchId);
    if (batchId === activeDetail?.id) {
      void detailQuery.refetch();
    }
  };

  const handleApplyMapping = () => {
    if (!activeDetail) {
      return;
    }
    setNotice(null);
    setActionError(null);
    patchMutation.mutate({
      batchId: activeDetail.id,
      mapping: normalizeMapping(mappingDraft),
      mode: modeDraft,
    });
  };

  const handleResetMapping = () => {
    if (!activeDetail) {
      return;
    }
    setMappingDraft(normalizeMapping(activeDetail.mapping ?? {}));
    setModeDraft(activeDetail.mode === "create_only" ? "create_only" : "create_or_merge");
  };

  const handleCommit = () => {
    if (!activeDetail) {
      return;
    }
    setNotice(null);
    setActionError(null);
    commitMutation.mutate(activeDetail.id);
  };

  const handleDownloadCsv = async () => {
    if (!activeDetail) {
      return;
    }
    setReportError(null);
    try {
      await downloadFile(
        apiUrl(
          `/imports/${activeDetail.id}/errors.csv?include_warnings=${includeWarnings}`,
        ),
        `import-${activeDetail.id}-errors.csv`,
      );
    } catch (error) {
      setReportError(getErrorMessage(error));
    }
  };

  const activePreview = activeDetail ? activeDetail.preview : null;
  const activeResult = activeDetail && isCommitted ? activeDetail.result : null;
  const summary = activeResult?.summary ?? activePreview?.summary;

  const requiredUnmapped = activePreview?.required_fields_unmapped ?? [];
  const mappingWarnings = activePreview?.mapping_warnings ?? [];
  const unmappedColumns = activePreview?.unmapped_columns ?? [];

  const mappingDirty =
    activeDetail !== null &&
    !isCommitted &&
    (modeDraft !== activeDetail.mode ||
      TARGET_FIELDS.some(
        (field) =>
          (mappingDraft[field.name] ?? null) !== (activeDetail.mapping?.[field.name] ?? null),
      ));

  const rows = activeResult?.rows ?? activePreview?.rows ?? [];
  const filteredRows = rows.filter((row) => {
    if (rowFilter === "all") {
      return true;
    }
    if (rowFilter === "attention") {
      return (
        row.errors.length > 0 || row.warnings.length > 0 || row.duplicate_matches.length > 0
      );
    }
    return row.action === rowFilter;
  });

  const history = importsQuery.data?.items ?? [];

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Import data</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Import companies from CSV, JSON or XLSX files with column mapping, validation,
          duplicate handling and a preview before anything is written.
        </p>
      </div>

      <Banner tone="info" title="Safe, repeatable imports">
        Uploading only creates a preview: no companies change until you commit. Committing is
        repeatable and protects manually edited fields and verified records. Supported column names
        include the legacy CSV header (name, category, address, lat, lng, website, email, phone,
        linkedin, facebook, description, sourceUrl), and other headers can be mapped manually.
      </Banner>

      {notice && (
        <Banner tone="success" onDismiss={() => setNotice(null)}>
          <span className="inline-flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4" />
            {notice}
          </span>
        </Banner>
      )}
      {actionError && <ErrorBanner message={actionError} onDismiss={() => setActionError(null)} />}

      <div className="grid gap-5 xl:grid-cols-[minmax(0,420px)_minmax(0,1fr)] xl:items-start">
        <div className="space-y-5">
          <Card>
            <CardHeader>
              <CardTitle>Upload a file</CardTitle>
              <CardDescription>
                CSV, JSON or XLSX up to the configured row and size limits.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form className="space-y-4" onSubmit={handleUpload}>
                <div className="flex flex-col gap-1.5">
                  <label
                    htmlFor="import-file"
                    className="text-xs font-medium text-foreground"
                  >
                    CSV, JSON or XLSX file
                  </label>
                  <input
                    id="import-file"
                    type="file"
                    accept=".csv,.json,.xlsx,text/csv,application/json,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                    className="block w-full cursor-pointer rounded-md border border-input bg-card text-sm text-foreground shadow-sm file:mr-3 file:cursor-pointer file:border-0 file:border-r file:border-border file:bg-muted file:px-3 file:py-2 file:text-xs file:font-medium file:text-foreground hover:file:bg-muted/80"
                  />
                  {file && (
                    <p className="truncate text-xs text-muted-foreground" title={file.name}>
                      Selected: {file.name}
                    </p>
                  )}
                </div>

                <div className="flex flex-col gap-1.5">
                  <label
                    htmlFor="import-upload-mode"
                    className="text-xs font-medium text-foreground"
                  >
                    Import mode
                  </label>
                  <Select
                    id="import-upload-mode"
                    value={uploadMode}
                    onChange={(event) =>
                      setUploadMode(
                        event.target.value === "create_only" ? "create_only" : "create_or_merge",
                      )
                    }
                  >
                    <option value="create_or_merge">Merge with existing records</option>
                    <option value="create_only">Create new records only</option>
                  </Select>
                  <p className="text-xs text-muted-foreground">
                    Merge updates matching companies and skips protected or duplicate rows. Create
                    only always creates new records and flags duplicates for review.
                  </p>
                </div>

                <Button
                  type="submit"
                  variant="primary"
                  loading={previewMutation.isPending}
                  className="w-full"
                >
                  <Upload className="h-4 w-4" />
                  Preview import
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex-row items-center justify-between gap-2">
              <div>
                <CardTitle>Import history</CardTitle>
                <CardDescription>Recent previews and committed batches.</CardDescription>
              </div>
              <Button
                variant="ghost"
                size="icon"
                aria-label="Refresh import history"
                onClick={() => void importsQuery.refetch()}
              >
                <RefreshCw className="h-3.5 w-3.5" />
              </Button>
            </CardHeader>
            <CardContent>
              {importsQuery.isPending ? (
                <LoadingState label="Loading import historyвЂ¦" className="py-8" />
              ) : importsQuery.isError ? (
                <ErrorState
                  message={getErrorMessage(importsQuery.error)}
                  onRetry={() => void importsQuery.refetch()}
                  className="py-8"
                />
              ) : history.length === 0 ? (
                <p className="py-4 text-sm text-muted-foreground">
                  No imports yet. Upload a file to create your first preview.
                </p>
              ) : (
                <ul className="max-h-[520px] space-y-2 overflow-y-auto pr-1">
                  {history.map((batch) => {
                    const selected = batch.id === selectedBatchId;
                    return (
                      <li key={batch.id}>
                        <button
                          type="button"
                          onClick={() => handleSelectBatch(batch.id)}
                          aria-pressed={selected}
                          className={cn(
                            "w-full rounded-lg border px-3 py-2.5 text-left transition",
                            selected
                              ? "border-primary/40 bg-accent shadow-sm"
                              : "border-border bg-card hover:bg-muted/60",
                          )}
                        >
                          <div className="flex items-center gap-2">
                            <FileSpreadsheet className="h-4 w-4 shrink-0 text-muted-foreground" />
                            <span className="min-w-0 flex-1 truncate text-sm font-medium text-foreground">
                              {batch.filename}
                            </span>
                            <Badge tone={batch.status === "committed" ? "emerald" : "amber"}>
                              {importStatusLabel(batch.status)}
                            </Badge>
                          </div>
                          <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-muted-foreground">
                            <span>{batch.format.toUpperCase()}</span>
                            <span>В·</span>
                            <span>{importModeLabel(batch.mode)}</span>
                            <span>В·</span>
                            <span>{formatDateTime(batch.created_at)}</span>
                          </div>
                          <div className="mt-1 text-[11px] text-muted-foreground">
                            {batch.row_count} rows В· {batch.create_count} create В·{" "}
                            {batch.update_count} update В· {batch.skip_count} skip В·{" "}
                            {batch.invalid_count} invalid
                            {batch.failed_count > 0 ? ` В· ${batch.failed_count} failed` : ""}
                          </div>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>

        <div className="space-y-5">
          {selectedBatchId === null ? (
            <EmptyState
              icon={<FileSpreadsheet className="h-5 w-5" />}
              title="No import selected"
              description="Upload a CSV, JSON or XLSX file to preview a mapping and validation report. You can also reopen a batch from the history."
            />
          ) : detailLoadError ? (
            <ErrorState
              message={detailLoadError}
              onRetry={() => void detailQuery.refetch()}
            />
          ) : !activeDetail || !activePreview || !summary ? (
            <LoadingState label="Loading import batchвЂ¦" />
          ) : (
            <>
              <Card>
                <CardHeader className="flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <CardTitle className="break-all">{activeDetail.filename}</CardTitle>
                      <Badge tone={isCommitted ? "emerald" : "amber"}>
                        {importStatusLabel(activeDetail.status)}
                      </Badge>
                      <Badge tone="slate">{activeDetail.format.toUpperCase()}</Badge>
                      <Badge tone="sky">{importModeLabel(activeDetail.mode)}</Badge>
                    </div>
                    <CardDescription className="mt-1">
                      Batch #{activeDetail.id} В· {activeDetail.row_count} row(s) В· uploaded{" "}
                      {formatDateTime(activeDetail.created_at)}
                      {activeDetail.committed_at
                        ? ` В· committed ${formatDateTime(activeDetail.committed_at)}`
                        : ""}
                    </CardDescription>
                  </div>
                  {!isCommitted && (
                    <div className="flex shrink-0 flex-col items-start gap-1 sm:items-end">
                      <Button
                        variant="primary"
                        loading={commitMutation.isPending}
                        disabled={requiredUnmapped.length > 0}
                        onClick={handleCommit}
                        title={
                          requiredUnmapped.length > 0
                            ? "Map the required fields before committing."
                            : undefined
                        }
                      >
                        <CheckCircle2 className="h-4 w-4" />
                        Commit import
                      </Button>
                      {requiredUnmapped.length > 0 && (
                        <span className="text-[11px] text-amber-800">
                          Map {requiredUnmapped.join(", ")} to commit.
                        </span>
                      )}
                    </div>
                  )}
                </CardHeader>
                <CardContent className="space-y-4">
                  {activeDetail.error_message && (
                    <Banner tone="warning" title="Commit finished with row failures">
                      {activeDetail.error_message}
                    </Banner>
                  )}
                  {requiredUnmapped.length > 0 && (
                    <Banner tone="danger" title="Required fields are not mapped">
                      Map a column to <span className="font-semibold">{requiredUnmapped.join(", ")}</span>{" "}
                      and re-evaluate the preview. Rows are invalid and the batch cannot be
                      committed until then.
                    </Banner>
                  )}
                  {mappingWarnings.length > 0 && requiredUnmapped.length === 0 && (
                    <Banner tone="warning" title="Mapping warnings">
                      <ul className="list-disc space-y-0.5 pl-4">
                        {mappingWarnings.map((warning, index) => (
                          <li key={index}>{warning}</li>
                        ))}
                      </ul>
                    </Banner>
                  )}
                  {isCommitted && activeDetail.result && (
                    <Banner tone="success" title="Import committed">
                      Created {activeDetail.result.created_company_ids.length} compan
                      {activeDetail.result.created_company_ids.length === 1 ? "y" : "ies"} and
                      updated {activeDetail.result.updated_company_ids.length}.{" "}
                      <Link to="/companies" className="font-medium underline">
                        View companies
                      </Link>
                    </Banner>
                  )}

                  <SummaryGrid summary={summary} />
                  <MissingFieldSummary summary={summary} />
                  {unmappedColumns.length > 0 && (
                    <p className="text-xs text-muted-foreground">
                      Unmapped columns in the file: {unmappedColumns.join(", ")}
                    </p>
                  )}
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Column mapping</CardTitle>
                  <CardDescription>
                    Match file columns to company fields. Leave a field unmapped to ignore the
                    column. Applying changes re-evaluates the preview without writing data.
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                    {TARGET_FIELDS.map((field) => (
                      <div key={field.name} className="flex flex-col gap-1">
                        <label
                          htmlFor={`mapping-${field.name}`}
                          className="text-xs font-medium text-foreground"
                        >
                          {field.label}
                          {field.required && <span className="ml-0.5 text-destructive">*</span>}
                        </label>
                        <Select
                          id={`mapping-${field.name}`}
                          value={mappingDraft[field.name] ?? ""}
                          disabled={isCommitted || patchMutation.isPending}
                          onChange={(event) =>
                            setMappingDraft((current) => ({
                              ...current,
                              [field.name]: event.target.value || null,
                            }))
                          }
                        >
                          <option value="">Not mapped</option>
                          {activeDetail.columns.map((column) => (
                            <option key={column} value={column}>
                              {column}
                            </option>
                          ))}
                        </Select>
                      </div>
                    ))}
                  </div>

                  <div className="flex flex-wrap items-end gap-3 border-t border-border pt-4">
                    <div className="flex w-full flex-col gap-1 sm:w-64">
                      <label
                        htmlFor="import-mode"
                        className="text-xs font-medium text-foreground"
                      >
                        Mode
                      </label>
                      <Select
                        id="import-mode"
                        value={modeDraft}
                        disabled={isCommitted || patchMutation.isPending}
                        onChange={(event) =>
                          setModeDraft(
                            event.target.value === "create_only"
                              ? "create_only"
                              : "create_or_merge",
                          )
                        }
                      >
                        <option value="create_or_merge">Merge with existing records</option>
                        <option value="create_only">Create new records only</option>
                      </Select>
                    </div>
                    <Button
                      variant="secondary"
                      loading={patchMutation.isPending}
                      disabled={isCommitted || !mappingDirty}
                      onClick={handleApplyMapping}
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                      Apply mapping &amp; re-evaluate
                    </Button>
                    <Button
                      variant="ghost"
                      disabled={isCommitted || !mappingDirty || patchMutation.isPending}
                      onClick={handleResetMapping}
                    >
                      Reset
                    </Button>
                  </div>
                  {isCommitted && (
                    <p className="text-xs text-muted-foreground">
                      This batch is committed. Mapping and mode can no longer be changed.
                    </p>
                  )}
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Error report</CardTitle>
                  <CardDescription>
                    Errors, skipped rows, duplicate flags and warnings can be exported as a UTF-8
                    CSV with the original file columns, or viewed as JSON.
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-3">
                  <div className="flex flex-wrap items-center gap-3">
                    <label className="inline-flex items-center gap-2 text-xs text-foreground">
                      <input
                        type="checkbox"
                        checked={includeWarnings}
                        onChange={(event) => setIncludeWarnings(event.target.checked)}
                        className="h-4 w-4 rounded border-input"
                      />
                      Include warnings in report
                    </label>
                    <Button variant="outline" size="sm" onClick={() => void handleDownloadCsv()}>
                      <Download className="h-3.5 w-3.5" />
                      Download error report (CSV)
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setShowJsonReport((current) => !current)}
                    >
                      {showJsonReport ? "Hide JSON report" : "View JSON report"}
                    </Button>
                  </div>
                  {reportError && (
                    <ErrorBanner message={reportError} onDismiss={() => setReportError(null)} />
                  )}
                  {showJsonReport && (
                    <div>
                      {errorsQuery.isPending ? (
                        <LoadingState label="Loading row reportвЂ¦" className="py-6" />
                      ) : errorsQuery.isError ? (
                        <ErrorState
                          message={getErrorMessage(errorsQuery.error)}
                          onRetry={() => void errorsQuery.refetch()}
                          className="py-6"
                        />
                      ) : errorsQuery.data ? (
                        <div className="space-y-2">
                          <p className="text-xs text-muted-foreground">
                            {errorsQuery.data.item_count} report item(s) across{" "}
                            {errorsQuery.data.total_rows} row(s).
                          </p>
                          <pre className="max-h-72 overflow-auto rounded-md border border-border bg-muted/40 p-3 text-[11px] leading-5 text-foreground">
                            {JSON.stringify(errorsQuery.data, null, 2)}
                          </pre>
                        </div>
                      ) : null}
                    </div>
                  )}
                </CardContent>
              </Card>

              <Card>
                <CardHeader className="flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                  <div>
                    <CardTitle>Row preview</CardTitle>
                    <CardDescription>
                      {isCommitted
                        ? "Stored commit result for each row."
                        : "Preview evaluated against the current database. Nothing is written until commit."}
                    </CardDescription>
                  </div>
                  <div className="flex w-full items-center gap-2 sm:w-auto">
                    <label htmlFor="import-row-filter" className="sr-only">
                      Filter rows
                    </label>
                    <Select
                      id="import-row-filter"
                      value={rowFilter}
                      onChange={(event) => setRowFilter(event.target.value as RowFilter)}
                      className="w-full sm:w-44"
                    >
                      {ROW_FILTERS.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </Select>
                  </div>
                </CardHeader>
                <CardContent>
                  {filteredRows.length === 0 ? (
                    <EmptyState
                      icon={<AlertTriangle className="h-5 w-5" />}
                      title="No rows match this filter"
                      description="Choose another row filter to see the evaluated rows."
                      className="py-8"
                    />
                  ) : (
                    <div className="-mx-2 overflow-x-auto">
                      <table className="w-full min-w-[960px] border-separate border-spacing-0 text-left text-sm">
                        <thead>
                          <tr className="text-[11px] uppercase tracking-wide text-muted-foreground">
                            <th className="border-b border-border px-2 py-2 font-semibold">#</th>
                            <th className="border-b border-border px-2 py-2 font-semibold">
                              Action
                            </th>
                            <th className="border-b border-border px-2 py-2 font-semibold">
                              Company
                            </th>
                            <th className="border-b border-border px-2 py-2 font-semibold">
                              Details
                            </th>
                            <th className="border-b border-border px-2 py-2 font-semibold">
                              Missing fields
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {filteredRows.map((row) => (
                            <tr key={row.row_number} className="align-top">
                              <td className="border-b border-border/70 px-2 py-2.5 text-xs tabular-nums text-muted-foreground">
                                {row.row_number}
                              </td>
                              <td className="border-b border-border/70 px-2 py-2.5">
                                <RowActionBadge row={row} />
                              </td>
                              <td className="border-b border-border/70 px-2 py-2.5">
                                <p className="max-w-[220px] break-words font-medium text-foreground">
                                  {row.name || <span className="text-muted-foreground">вЂ”</span>}
                                </p>
                                <div className="mt-1 flex flex-wrap gap-1">
                                  {row.category && <Badge tone="slate">{row.category}</Badge>}
                                  {row.source_record_id && (
                                    <span
                                      className="max-w-[200px] truncate text-[10px] text-muted-foreground"
                                      title={row.source_record_id}
                                    >
                                      {row.source_record_id}
                                    </span>
                                  )}
                                </div>
                              </td>
                              <td className="max-w-[460px] border-b border-border/70 px-2 py-2.5">
                                <RowDetails row={row} />
                              </td>
                              <td className="border-b border-border/70 px-2 py-2.5">
                                <div className="hidden flex-wrap gap-1 xl:flex">
                                  {row.missing_fields.length === 0 ? (
                                    <span className="text-xs text-muted-foreground">None</span>
                                  ) : (
                                    row.missing_fields.map((field) => (
                                      <Badge key={field} tone="amber">
                                        {importMissingFieldLabel(field)}
                                      </Badge>
                                    ))
                                  )}
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </CardContent>
              </Card>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
