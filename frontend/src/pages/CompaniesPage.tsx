import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ChevronDown,
  Download,
  ExternalLink,
  Loader2,
  Map as MapIcon,
  Plus,
  RotateCcw,
  Search,
  SlidersHorizontal,
} from "lucide-react";
import { apiFetch, getErrorMessage } from "@/lib/api";
import {
  buildExportUrl,
  companyQueryString,
  countActiveFilters,
  downloadCompaniesExport,
  filtersFromSearchParams,
  filtersToSearchParams,
  mapUrlFromFilters,
  type CompanyFilterState,
} from "@/lib/query";
import {
  CATEGORIES,
  VERIFICATION_STATUSES,
  categoryLabel,
  formatDate,
  verificationLabel,
} from "@/lib/format";
import { useDebouncedValue } from "@/hooks/useDebouncedValue";
import type {
  CompanySummary,
  DistrictRead,
  DuplicateCandidate,
  Page,
  SourceRead,
} from "@/types";
import { Button, buttonClassName } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Select, TextInput } from "@/components/ui/Form";
import {
  CategoryBadge,
  QualityBadge,
  VerificationBadge,
  qualityBarClass,
} from "@/components/StatusBadges";
import { Pagination } from "@/components/Pagination";
import { Banner, EmptyState, ErrorBanner, ErrorState, LoadingState } from "@/components/States";
import { CreateCompanyModal } from "@/components/modals/CreateCompanyModal";

const SORT_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "quality:desc", label: "Quality score (high to low)" },
  { value: "name:asc", label: "Name (A–Z)" },
  { value: "name:desc", label: "Name (Z–A)" },
  { value: "updated_at:desc", label: "Recently updated" },
  { value: "created_at:desc", label: "Newest first" },
  { value: "last_discovered_at:desc", label: "Recently discovered" },
];

function sanitizeScoreInput(raw: string): string {
  if (raw === "") return "";
  const value = Number(raw);
  if (!Number.isFinite(value)) return "";
  return String(Math.min(100, Math.max(0, value)));
}

export function CompaniesPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const filters = useMemo(() => filtersFromSearchParams(searchParams), [searchParams]);
  const queryString = useMemo(() => companyQueryString(filters), [filters]);
  const activeFilterCount = countActiveFilters(filters);

  const updateFilters = useCallback(
    (patch: Partial<CompanyFilterState>, options: { replace?: boolean } = {}) => {
      setSearchParams(
        (previous) => {
          const next: CompanyFilterState = {
            ...filtersFromSearchParams(previous),
            ...patch,
          };
          if (!("page" in patch)) {
            next.page = 1;
          }
          return filtersToSearchParams(next);
        },
        { replace: options.replace ?? false },
      );
    },
    [setSearchParams],
  );

  // Search input is debounced before it is committed to the URL.
  const [searchInput, setSearchInput] = useState(filters.q);
  const debouncedSearch = useDebouncedValue(searchInput, 350);

  useEffect(() => {
    setSearchInput(filters.q);
  }, [filters.q]);

  useEffect(() => {
    const next = debouncedSearch.trim();
    if (next !== filters.q) {
      updateFilters({ q: next, page: 1 }, { replace: true });
    }
  }, [debouncedSearch, filters.q, updateFilters]);

  const [showMore, setShowMore] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(() => new Set());
  const [exporting, setExporting] = useState<"csv" | "xlsx" | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  useEffect(() => {
    setSelectedIds(new Set());
  }, [queryString]);

  const companiesQuery = useQuery({
    queryKey: ["companies", queryString],
    queryFn: () => apiFetch<Page<CompanySummary>>(`/companies?${queryString}`),
    placeholderData: keepPreviousData,
  });

  const districtsQuery = useQuery({
    queryKey: ["districts"],
    queryFn: () => apiFetch<DistrictRead[]>("/districts"),
  });

  const sourcesQuery = useQuery({
    queryKey: ["sources"],
    queryFn: () => apiFetch<SourceRead[]>("/sources"),
  });

  const pendingQuery = useQuery({
    queryKey: ["duplicates", "pending", "count"],
    queryFn: () => apiFetch<DuplicateCandidate[]>("/duplicates?status=pending"),
  });
  const pendingCount = pendingQuery.data?.length ?? 0;

  const items = companiesQuery.data?.items ?? [];
  const allVisibleSelected = items.length > 0 && items.every((item) => selectedIds.has(item.id));

  const toggleSelected = (id: number) => {
    setSelectedIds((previous) => {
      const next = new Set(previous);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  };

  const toggleAllVisible = () => {
    if (allVisibleSelected) {
      setSelectedIds(new Set());
      return;
    }
    setSelectedIds(new Set(items.map((item) => item.id)));
  };

  const resetFilters = () => {
    setSearchInput("");
    setSearchParams(new URLSearchParams(), { replace: true });
  };

  const handleExport = async (format: "csv" | "xlsx") => {
    setExporting(format);
    setExportError(null);
    try {
      const ids = selectedIds.size > 0 ? Array.from(selectedIds) : undefined;
      await downloadCompaniesExport(format, filters, ids);
    } catch (error) {
      setExportError(getErrorMessage(error));
    } finally {
      setExporting(null);
    }
  };

  const setQualityFilter = (key: "min_quality" | "max_quality", raw: string) => {
    const value = sanitizeScoreInput(raw);
    const patch: Partial<CompanyFilterState> = { page: 1 };
    if (key === "min_quality") {
      patch.min_quality = value;
      const other = Number(filters.max_quality);
      if (value !== "" && filters.max_quality !== "" && Number(value) > other) {
        patch.max_quality = "";
      }
    } else {
      patch.max_quality = value;
      const other = Number(filters.min_quality);
      if (value !== "" && filters.min_quality !== "" && Number(value) < other) {
        patch.min_quality = "";
      }
    }
    updateFilters(patch);
  };

  const sortValue = `${filters.sort_by}:${filters.sort_order}`;
  const advancedActive =
    filters.has_website !== "" ||
    filters.has_location !== "" ||
    filters.verification_status !== "" ||
    filters.source_id !== "" ||
    filters.needs_review !== "" ||
    filters.min_quality !== "" ||
    filters.max_quality !== "";

  const totalPages = companiesQuery.data?.pages ?? 0;
  const total = companiesQuery.data?.total ?? 0;

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Companies</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Search, filter and export your Novi Sad lead directory.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" onClick={() => setCreateOpen(true)}>
            <Plus className="h-4 w-4" />
            Add company
          </Button>
          <Link
            to={mapUrlFromFilters(filters)}
            className={buttonClassName({ variant: "outline" })}
            title="Open the map with the current directory filters"
          >
            <MapIcon className="h-4 w-4" />
            View on map
          </Link>
          <Button
            variant="outline"
            onClick={() => void handleExport("csv")}
            loading={exporting === "csv"}
            disabled={exporting !== null}
            title={buildExportUrl("csv", filters, selectedIds.size ? Array.from(selectedIds) : undefined)}
          >
            {exporting !== "csv" && <Download className="h-4 w-4" />}
            {selectedIds.size > 0 ? `Export selected CSV (${selectedIds.size})` : "Export CSV"}
          </Button>
          <Button
            variant="outline"
            onClick={() => void handleExport("xlsx")}
            loading={exporting === "xlsx"}
            disabled={exporting !== null}
            title={buildExportUrl("xlsx", filters, selectedIds.size ? Array.from(selectedIds) : undefined)}
          >
            {exporting !== "xlsx" && <Download className="h-4 w-4" />}
            {selectedIds.size > 0 ? `Export selected XLSX (${selectedIds.size})` : "Export XLSX"}
          </Button>
        </div>
      </div>

      {pendingCount > 0 && (
        <Banner
          tone="warning"
          title={`${pendingCount} possible duplicate ${pendingCount === 1 ? "pair needs" : "pairs need"} review`}
          action={
            <Link to="/duplicates" className="text-xs font-semibold underline underline-offset-2">
              Review duplicates →
            </Link>
          }
        >
          Records flagged for review stay visible in the directory until the pair is merged or
          dismissed.
        </Banner>
      )}

      {exportError && <ErrorBanner message={exportError} onDismiss={() => setExportError(null)} />}

      <Card className="p-4">
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-12">
          <div className="relative xl:col-span-4">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
              aria-hidden="true"
            />
            <TextInput
              aria-label="Search companies"
              value={searchInput}
              onChange={(event) => setSearchInput(event.target.value)}
              placeholder="Search name, description, contact, address…"
              className="pl-9"
            />
          </div>

          <div className="xl:col-span-2">
            <Select
              aria-label="Category filter"
              value={filters.category}
              onChange={(event) =>
                updateFilters({ category: event.target.value, page: 1 })
              }
            >
              <option value="">All categories</option>
              {CATEGORIES.map((category) => (
                <option key={category} value={category}>
                  {categoryLabel(category)}
                </option>
              ))}
            </Select>
          </div>

          <div className="xl:col-span-2">
            <Select
              aria-label="District filter"
              value={filters.district_id}
              onChange={(event) =>
                updateFilters({ district_id: event.target.value, page: 1 })
              }
            >
              <option value="">All districts</option>
              {(districtsQuery.data ?? []).map((district) => (
                <option key={district.id} value={String(district.id)}>
                  {district.name} ({district.company_count})
                </option>
              ))}
            </Select>
          </div>

          <div className="xl:col-span-2">
            <Select
              aria-label="Sort companies"
              value={sortValue}
              onChange={(event) => {
                const [sort_by, sort_order] = event.target.value.split(":");
                updateFilters({
                  sort_by,
                  sort_order: sort_order === "asc" ? "asc" : "desc",
                  page: 1,
                });
              }}
            >
              {SORT_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </div>

          <div className="flex items-center gap-2 xl:col-span-2">
            <Button
              variant="outline"
              className="flex-1"
              onClick={() => setShowMore((value) => !value)}
              aria-expanded={showMore}
            >
              <SlidersHorizontal className="h-4 w-4" />
              Filters
              {activeFilterCount > 0 && (
                <span className="rounded-full bg-accent px-1.5 text-[10px] font-semibold text-accent-foreground">
                  {activeFilterCount}
                </span>
              )}
              <ChevronDown
                className={`h-3.5 w-3.5 transition-transform ${showMore ? "rotate-180" : ""}`}
              />
            </Button>
            {activeFilterCount > 0 && (
              <Button
                variant="ghost"
                size="icon"
                onClick={resetFilters}
                title="Reset all filters"
                aria-label="Reset all filters"
              >
                <RotateCcw className="h-4 w-4" />
              </Button>
            )}
          </div>

          <div className="xl:col-span-2">
            <Select
              aria-label="Has email filter"
              value={filters.has_email}
              onChange={(event) =>
                updateFilters({
                  has_email: event.target.value as CompanyFilterState["has_email"],
                  page: 1,
                })
              }
            >
              <option value="">Email: any</option>
              <option value="true">Has email</option>
              <option value="false">No email</option>
            </Select>
          </div>

          <div className="xl:col-span-2">
            <Select
              aria-label="Has phone filter"
              value={filters.has_phone}
              onChange={(event) =>
                updateFilters({
                  has_phone: event.target.value as CompanyFilterState["has_phone"],
                  page: 1,
                })
              }
            >
              <option value="">Phone: any</option>
              <option value="true">Has phone</option>
              <option value="false">No phone</option>
            </Select>
          </div>

          <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground md:col-span-2 xl:col-span-8 xl:justify-end">
            <span>
              {companiesQuery.isFetching && !companiesQuery.isPending && (
                <span className="inline-flex items-center gap-1.5">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" /> Updating…
                </span>
              )}
            </span>
            <span>
              <span className="font-semibold text-foreground">{total}</span>{" "}
              {total === 1 ? "company" : "companies"} found
            </span>
          </div>
        </div>

        {showMore && (
          <div className="mt-4 grid gap-3 border-t border-border pt-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
            <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
              Website
              <Select
                aria-label="Has website filter"
                value={filters.has_website}
                onChange={(event) =>
                  updateFilters({
                    has_website: event.target.value as CompanyFilterState["has_website"],
                    page: 1,
                  })
                }
              >
                <option value="">Any</option>
                <option value="true">Has website</option>
                <option value="false">No website</option>
              </Select>
            </label>

            <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
              Location
              <Select
                aria-label="Has location filter"
                value={filters.has_location}
                onChange={(event) =>
                  updateFilters({
                    has_location: event.target.value as CompanyFilterState["has_location"],
                    page: 1,
                  })
                }
              >
                <option value="">Any</option>
                <option value="true">Has coordinates</option>
                <option value="false">No coordinates</option>
              </Select>
            </label>

            <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
              Verification
              <Select
                aria-label="Verification status filter"
                value={filters.verification_status}
                onChange={(event) =>
                  updateFilters({ verification_status: event.target.value, page: 1 })
                }
              >
                <option value="">Any status</option>
                {VERIFICATION_STATUSES.map((status) => (
                  <option key={status} value={status}>
                    {verificationLabel(status)}
                  </option>
                ))}
              </Select>
            </label>

            <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
              Source
              <Select
                aria-label="Source filter"
                value={filters.source_id}
                onChange={(event) =>
                  updateFilters({ source_id: event.target.value, page: 1 })
                }
              >
                <option value="">Any source</option>
                {(sourcesQuery.data ?? []).map((source) => (
                  <option key={source.id} value={String(source.id)}>
                    {source.name} ({source.company_count})
                  </option>
                ))}
              </Select>
            </label>

            <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
              Needs review
              <Select
                aria-label="Needs review filter"
                value={filters.needs_review}
                onChange={(event) =>
                  updateFilters({
                    needs_review: event.target.value as CompanyFilterState["needs_review"],
                    page: 1,
                  })
                }
              >
                <option value="">Any</option>
                <option value="true">Needs review</option>
                <option value="false">Not flagged</option>
              </Select>
            </label>

            <div className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
              Quality score
              <div className="flex items-center gap-1.5">
                <TextInput
                  type="number"
                  min={0}
                  max={100}
                  step={5}
                  aria-label="Minimum quality score"
                  placeholder="Min"
                  value={filters.min_quality}
                  onChange={(event) => setQualityFilter("min_quality", event.target.value)}
                />
                <span className="text-muted-foreground">–</span>
                <TextInput
                  type="number"
                  min={0}
                  max={100}
                  step={5}
                  aria-label="Maximum quality score"
                  placeholder="Max"
                  value={filters.max_quality}
                  onChange={(event) => setQualityFilter("max_quality", event.target.value)}
                />
              </div>
            </div>

            {advancedActive && (
              <div className="sm:col-span-2 lg:col-span-3 xl:col-span-6">
                <Button variant="ghost" size="sm" onClick={resetFilters}>
                  <RotateCcw className="h-3.5 w-3.5" />
                  Clear all filters
                </Button>
              </div>
            )}
          </div>
        )}
      </Card>

      {companiesQuery.isPending ? (
        <LoadingState label="Loading companies…" />
      ) : companiesQuery.isError ? (
        <ErrorState
          message={getErrorMessage(companiesQuery.error)}
          onRetry={() => void companiesQuery.refetch()}
        />
      ) : items.length === 0 ? (
        <EmptyState
          title={
            activeFilterCount > 0
              ? "No companies match the current filters"
              : "No companies yet"
          }
          description={
            activeFilterCount > 0
              ? "Try broadening your search or resetting the filters."
              : "Add a company manually to start your directory. Automated discovery arrives in Phase 3."
          }
          action={
            activeFilterCount > 0 ? (
              <Button variant="outline" onClick={resetFilters}>
                <RotateCcw className="h-4 w-4" />
                Reset filters
              </Button>
            ) : (
              <Button variant="primary" onClick={() => setCreateOpen(true)}>
                <Plus className="h-4 w-4" />
                Add company
              </Button>
            )
          }
        />
      ) : (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[980px] text-left text-sm">
              <thead className="border-b border-border bg-muted/50 text-[11px] uppercase tracking-wide text-muted-foreground">
                <tr>
                  <th className="w-10 px-4 py-2.5">
                    <input
                      type="checkbox"
                      aria-label="Select all visible companies"
                      className="h-4 w-4 cursor-pointer rounded border-input accent-indigo-600"
                      checked={allVisibleSelected}
                      onChange={toggleAllVisible}
                    />
                  </th>
                  <th className="px-3 py-2.5 font-medium">Company</th>
                  <th className="px-3 py-2.5 font-medium">Contacts</th>
                  <th className="px-3 py-2.5 font-medium">Location</th>
                  <th className="px-3 py-2.5 font-medium">Quality</th>
                  <th className="px-3 py-2.5 font-medium">Verification</th>
                  <th className="px-3 py-2.5 font-medium">Sources</th>
                  <th className="px-4 py-2.5 font-medium">Updated</th>
                </tr>
              </thead>
              <tbody className={companiesQuery.isFetching ? "opacity-60 transition-opacity" : ""}>
                {items.map((company) => (
                  <tr
                    key={company.id}
                    className="border-b border-border/70 align-top last:border-0 hover:bg-muted/30"
                  >
                    <td className="px-4 py-3">
                      <input
                        type="checkbox"
                        aria-label={`Select ${company.name}`}
                        className="mt-0.5 h-4 w-4 cursor-pointer rounded border-input accent-indigo-600"
                        checked={selectedIds.has(company.id)}
                        onChange={() => toggleSelected(company.id)}
                      />
                    </td>
                    <td className="max-w-[300px] px-3 py-3">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Link
                          to={`/companies/${company.id}`}
                          className="font-medium text-foreground hover:text-primary hover:underline"
                        >
                          {company.name}
                        </Link>
                        {company.needs_review && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
                            <AlertTriangle className="h-3 w-3" />
                            Needs review
                          </span>
                        )}
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5">
                        <CategoryBadge category={company.category} label={company.category_label} />
                        {company.website && (
                          <a
                            href={company.website}
                            target="_blank"
                            rel="noreferrer noopener"
                            className="inline-flex max-w-[180px] items-center gap-1 truncate text-xs text-primary hover:underline"
                          >
                            <span className="truncate">{company.website_domain ?? company.website}</span>
                            <ExternalLink className="h-3 w-3 shrink-0" />
                          </a>
                        )}
                      </div>
                      {company.description && (
                        <p className="mt-1 line-clamp-2 text-xs text-muted-foreground">
                          {company.description}
                        </p>
                      )}
                    </td>
                    <td className="px-3 py-3 text-xs">
                      {company.primary_email ? (
                        <a
                          href={`mailto:${company.primary_email}`}
                          className="block truncate text-foreground hover:text-primary hover:underline"
                          title={company.primary_email}
                        >
                          {company.primary_email}
                        </a>
                      ) : (
                        <span className="text-muted-foreground">No email</span>
                      )}
                      {company.primary_phone ? (
                        <a
                          href={`tel:${company.primary_phone}`}
                          className="mt-0.5 block text-foreground hover:text-primary hover:underline"
                        >
                          {company.primary_phone}
                        </a>
                      ) : (
                        <span className="mt-0.5 block text-muted-foreground">No phone</span>
                      )}
                      <div className="mt-1 text-[11px] text-muted-foreground">
                        {company.email_count} email{company.email_count === 1 ? "" : "s"} ·{" "}
                        {company.phone_count} phone{company.phone_count === 1 ? "" : "s"}
                      </div>
                    </td>
                    <td className="max-w-[200px] px-3 py-3 text-xs">
                      {company.district_name ? (
                        <span className="inline-block rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-700">
                          {company.district_name}
                        </span>
                      ) : (
                        <span className="text-muted-foreground">No district</span>
                      )}
                      <p className="mt-1 line-clamp-2 text-muted-foreground">
                        {company.address ?? "No address"}
                      </p>
                      {company.latitude !== null && company.longitude !== null && (
                        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-muted-foreground">
                          <span>
                            {company.latitude.toFixed(4)}, {company.longitude.toFixed(4)}
                          </span>
                          <Link
                            to={mapUrlFromFilters(filters, company.id)}
                            className="inline-flex items-center gap-0.5 font-medium text-primary hover:underline"
                            aria-label={`Show ${company.name} on map`}
                          >
                            <MapIcon className="h-3 w-3 shrink-0" />
                            Map
                            <span className="sr-only"> for {company.name}</span>
                          </Link>
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-3">
                      <QualityBadge score={company.data_quality_score} />
                      <div className="mt-1.5 h-1.5 w-24 overflow-hidden rounded-full bg-muted">
                        <div
                          className={`h-full rounded-full ${qualityBarClass(company.data_quality_score)}`}
                          style={{ width: `${Math.max(0, Math.min(100, company.data_quality_score))}%` }}
                        />
                      </div>
                    </td>
                    <td className="px-3 py-3">
                      <VerificationBadge status={company.verification_status} />
                      <p className="mt-1 text-[11px] text-muted-foreground">
                        {company.last_verified_at
                          ? `Checked ${formatDate(company.last_verified_at)}`
                          : "Never verified"}
                      </p>
                    </td>
                    <td className="px-3 py-3 text-xs">
                      <span className="font-medium">{company.source_count}</span>{" "}
                      <span className="text-muted-foreground">
                        {company.source_count === 1 ? "source" : "sources"}
                      </span>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-xs text-muted-foreground">
                      {formatDate(company.updated_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <Pagination
            page={filters.page}
            pages={totalPages}
            total={total}
            pageSize={filters.page_size}
            onPageChange={(page) => updateFilters({ page })}
            onPageSizeChange={(page_size) => updateFilters({ page_size, page: 1 })}
          />
        </Card>
      )}

      <p className="text-[11px] text-muted-foreground">
        Exports include every active company matching the current filters
        {selectedIds.size > 0 ? " (or only the selected rows)" : ""}, capped by the server limit.
        Use the column headers in CSV/XLSX for lead outreach.
      </p>

      <CreateCompanyModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={(company) => navigate(`/companies/${company.id}`)}
      />
    </div>
  );
}
