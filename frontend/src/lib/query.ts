import { apiUrl, downloadFile } from "@/lib/api";
import type { DuplicateMatch } from "@/types";

export type TriState = "" | "true" | "false";

export interface CompanyFilterState {
  q: string;
  category: string;
  district_id: string;
  source_id: string;
  has_email: TriState;
  has_phone: TriState;
  has_website: TriState;
  has_location: TriState;
  verification_status: string;
  needs_review: TriState;
  min_quality: string;
  max_quality: string;
  sort_by: string;
  sort_order: "asc" | "desc";
  page: number;
  page_size: number;
}

export const DEFAULT_FILTERS: CompanyFilterState = {
  q: "",
  category: "",
  district_id: "",
  source_id: "",
  has_email: "",
  has_phone: "",
  has_website: "",
  has_location: "",
  verification_status: "",
  needs_review: "",
  min_quality: "",
  max_quality: "",
  sort_by: "quality",
  sort_order: "desc",
  page: 1,
  page_size: 25,
};

const CATEGORY_VALUES = ["it", "logistics", "other", "uncertain"];
const VERIFICATION_VALUES = [
  "discovered",
  "source_confirmed",
  "partially_verified",
  "verified",
  "unverified",
  "invalid",
  "needs_review",
];
const SORT_VALUES = ["quality", "name", "created_at", "updated_at", "last_discovered_at"];
const PAGE_SIZES = [10, 25, 50, 100, 200];

function first(value: string | null): string {
  return (value ?? "").trim();
}

function triState(value: string | null): TriState {
  return value === "true" || value === "false" ? value : "";
}

function positiveInt(value: string | null, fallback: number): number {
  if (!value) {
    return fallback;
  }
  const parsed = Number(value);
  if (!Number.isInteger(parsed) || parsed < 1) {
    return fallback;
  }
  return parsed;
}

function scoreValue(value: string | null): string {
  const raw = first(value);
  if (!raw) {
    return "";
  }
  const parsed = Number(raw);
  if (!Number.isFinite(parsed)) {
    return "";
  }
  return String(Math.min(100, Math.max(0, parsed)));
}

export function filtersFromSearchParams(input: URLSearchParams | string): CompanyFilterState {
  const params = typeof input === "string" ? new URLSearchParams(input) : input;
  const category = first(params.get("category"));
  const verification = first(params.get("verification_status"));
  const sortBy = first(params.get("sort_by"));
  const sortOrder = first(params.get("sort_order"));
  const pageSize = positiveInt(params.get("page_size"), DEFAULT_FILTERS.page_size);
  let minQuality = scoreValue(params.get("min_quality"));
  let maxQuality = scoreValue(params.get("max_quality"));
  if (minQuality !== "" && maxQuality !== "" && Number(minQuality) > Number(maxQuality)) {
    [minQuality, maxQuality] = [maxQuality, minQuality];
  }
  return {
    q: first(params.get("q")),
    category: CATEGORY_VALUES.includes(category) ? category : "",
    district_id: /^\d+$/.test(first(params.get("district_id"))) ? first(params.get("district_id")) : "",
    source_id: /^\d+$/.test(first(params.get("source_id"))) ? first(params.get("source_id")) : "",
    has_email: triState(params.get("has_email")),
    has_phone: triState(params.get("has_phone")),
    has_website: triState(params.get("has_website")),
    has_location: triState(params.get("has_location")),
    verification_status: VERIFICATION_VALUES.includes(verification) ? verification : "",
    needs_review: triState(params.get("needs_review")),
    min_quality: minQuality,
    max_quality: maxQuality,
    sort_by: SORT_VALUES.includes(sortBy) ? sortBy : DEFAULT_FILTERS.sort_by,
    sort_order: sortOrder === "asc" || sortOrder === "desc" ? sortOrder : DEFAULT_FILTERS.sort_order,
    page: positiveInt(params.get("page"), 1),
    page_size: PAGE_SIZES.includes(pageSize) ? pageSize : DEFAULT_FILTERS.page_size,
  };
}

interface QueryOptions {
  paging?: boolean;
  ids?: number[];
  omitSort?: boolean;
}

export function filtersToSearchParams(
  filters: CompanyFilterState,
  options: QueryOptions = {},
): URLSearchParams {
  const { paging = true, ids, omitSort = false } = options;
  const params = new URLSearchParams();
  if (filters.q.trim()) {
    params.set("q", filters.q.trim());
  }
  if (filters.category) {
    params.set("category", filters.category);
  }
  if (filters.district_id) {
    params.set("district_id", filters.district_id);
  }
  if (filters.source_id) {
    params.set("source_id", filters.source_id);
  }
  if (filters.has_email) {
    params.set("has_email", filters.has_email);
  }
  if (filters.has_phone) {
    params.set("has_phone", filters.has_phone);
  }
  if (filters.has_website) {
    params.set("has_website", filters.has_website);
  }
  if (filters.has_location) {
    params.set("has_location", filters.has_location);
  }
  if (filters.verification_status) {
    params.set("verification_status", filters.verification_status);
  }
  if (filters.needs_review) {
    params.set("needs_review", filters.needs_review);
  }
  if (filters.min_quality !== "") {
    params.set("min_quality", filters.min_quality);
  }
  if (filters.max_quality !== "") {
    params.set("max_quality", filters.max_quality);
  }
  if (!omitSort) {
    params.set("sort_by", filters.sort_by);
    params.set("sort_order", filters.sort_order);
  }
  if (paging) {
    params.set("page", String(filters.page));
    params.set("page_size", String(filters.page_size));
  }
  if (ids && ids.length > 0) {
    params.set("ids", ids.join(","));
  }
  return params;
}

export function companyQueryString(
  filters: CompanyFilterState,
  options: QueryOptions = {},
): string {
  return filtersToSearchParams(filters, options).toString();
}

export interface MapFilterState {
  q: string;
  category: string;
  district_id: string;
  has_email: TriState;
  has_website: TriState;
  verification_status: string;
  needs_review: TriState;
}

export const DEFAULT_MAP_FILTERS: MapFilterState = {
  q: "",
  category: "",
  district_id: "",
  has_email: "",
  has_website: "",
  verification_status: "",
  needs_review: "",
};

export function mapFiltersFromSearchParams(input: URLSearchParams | string): MapFilterState {
  const params = typeof input === "string" ? new URLSearchParams(input) : input;
  const category = first(params.get("category"));
  const verification = first(params.get("verification_status"));
  const district = first(params.get("district_id"));
  return {
    q: first(params.get("q")),
    category: CATEGORY_VALUES.includes(category) ? category : "",
    district_id: /^\d+$/.test(district) ? district : "",
    has_email: triState(params.get("has_email")),
    has_website: triState(params.get("has_website")),
    verification_status: VERIFICATION_VALUES.includes(verification) ? verification : "",
    needs_review: triState(params.get("needs_review")),
  };
}

export function mapFiltersToSearchParams(
  filters: MapFilterState,
  companyId?: number | null,
): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.q.trim()) {
    params.set("q", filters.q.trim());
  }
  if (filters.category) {
    params.set("category", filters.category);
  }
  if (filters.district_id) {
    params.set("district_id", filters.district_id);
  }
  if (filters.has_email) {
    params.set("has_email", filters.has_email);
  }
  if (filters.has_website) {
    params.set("has_website", filters.has_website);
  }
  if (filters.verification_status) {
    params.set("verification_status", filters.verification_status);
  }
  if (filters.needs_review) {
    params.set("needs_review", filters.needs_review);
  }
  if (companyId !== null && companyId !== undefined && Number.isInteger(companyId) && companyId > 0) {
    params.set("company", String(companyId));
  }
  return params;
}

/** Query string for GET /companies/map (map filters only, no paging or sort). */
export function mapQueryString(filters: MapFilterState): string {
  return mapFiltersToSearchParams(filters).toString();
}

export function companyIdFromSearchParams(input: URLSearchParams | string): number | null {
  const params = typeof input === "string" ? new URLSearchParams(input) : input;
  const raw = first(params.get("company"));
  if (!/^\d+$/.test(raw)) {
    return null;
  }
  const parsed = Number(raw);
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : null;
}

export function countActiveMapFilters(filters: MapFilterState): number {
  const keys: Array<keyof MapFilterState> = [
    "q",
    "category",
    "district_id",
    "has_email",
    "has_website",
    "verification_status",
    "needs_review",
  ];
  return keys.reduce((count, key) => count + (filters[key] !== "" ? 1 : 0), 0);
}

export function mapFiltersFromCompanyFilters(filters: CompanyFilterState): MapFilterState {
  return {
    q: filters.q,
    category: filters.category,
    district_id: filters.district_id,
    has_email: filters.has_email,
    has_website: filters.has_website,
    verification_status: filters.verification_status,
    needs_review: filters.needs_review,
  };
}

/** Build a /map URL from directory or map filters, optionally selecting a company. */
export function mapUrlFromFilters(
  filters: CompanyFilterState | MapFilterState,
  companyId?: number | null,
): string {
  const mapFilters = "sort_by" in filters ? mapFiltersFromCompanyFilters(filters) : filters;
  const query = mapFiltersToSearchParams(mapFilters, companyId).toString();
  return query ? `/map?${query}` : "/map";
}

export function buildExportUrl(
  format: "csv" | "xlsx",
  filters: CompanyFilterState,
  ids?: number[],
): string {
  const params = filtersToSearchParams(filters, {
    paging: false,
    ids,
    omitSort: false,
  });
  // When specific ids are requested the filter set is still applied as an
  // intersection by the API; ignore empty sort defaults to keep URLs tidy.
  const query = params.toString();
  return apiUrl(`/export/companies.${format}${query ? `?${query}` : ""}`);
}

export function countActiveFilters(filters: CompanyFilterState): number {
  const keys: Array<keyof CompanyFilterState> = [
    "q",
    "category",
    "district_id",
    "source_id",
    "has_email",
    "has_phone",
    "has_website",
    "has_location",
    "verification_status",
    "needs_review",
    "min_quality",
    "max_quality",
  ];
  return keys.reduce((count, key) => {
    const value = filters[key];
    return count + (value !== "" && value !== DEFAULT_FILTERS[key] ? 1 : 0);
  }, 0);
}

export async function downloadCompaniesExport(
  format: "csv" | "xlsx",
  filters: CompanyFilterState,
  ids?: number[],
): Promise<void> {
  const url = buildExportUrl(format, filters, ids);
  await downloadFile(url, `novi-sad-companies.${format}`);
}

export function extractDuplicateMatches(error: unknown): DuplicateMatch[] {
  if (
    typeof error === "object" &&
    error !== null &&
    "details" in error &&
    typeof (error as { details?: unknown }).details === "object" &&
    (error as { details?: unknown }).details !== null
  ) {
    const details = (error as { details: { matches?: unknown } }).details;
    if (Array.isArray(details.matches)) {
      return details.matches as DuplicateMatch[];
    }
  }
  return [];
}
