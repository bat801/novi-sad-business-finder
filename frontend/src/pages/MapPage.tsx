import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  Building2,
  ExternalLink,
  MapPin,
  RefreshCw,
  RotateCcw,
  Search,
} from "lucide-react";
import { apiFetch, getErrorMessage } from "@/lib/api";
import { cn } from "@/lib/cn";
import { useDebouncedValue } from "@/hooks/useDebouncedValue";
import {
  CATEGORIES,
  VERIFICATION_STATUSES,
  categoryLabel,
  verificationLabel,
} from "@/lib/format";
import { isApproximateLocation, mapPointColor } from "@/lib/map";
import {
  DEFAULT_MAP_FILTERS,
  companyIdFromSearchParams,
  countActiveMapFilters,
  mapFiltersFromSearchParams,
  mapFiltersToSearchParams,
  mapQueryString,
  type MapFilterState,
} from "@/lib/query";
import type {
  CompanyMapPoint,
  DistrictFeatureCollection,
  MapResponse,
} from "@/types";
import { Badge } from "@/components/ui/Badge";
import { Button, buttonClassName } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Field, Select, TextInput } from "@/components/ui/Form";
import { CategoryBadge, VerificationBadge } from "@/components/StatusBadges";
import { Banner, EmptyState, ErrorState, LoadingState } from "@/components/States";
import { MapView, type MapViewHandle } from "@/components/MapView";

const TRI_STATE_OPTIONS = [
  { value: "", label: "Any" },
  { value: "true", label: "Yes" },
  { value: "false", label: "No" },
] as const;

const EMPTY_POINTS: CompanyMapPoint[] = [];

function MapLegend() {
  return (
    <div
      className="flex flex-wrap items-center gap-3 text-[11px] text-muted-foreground"
      aria-label="Map marker legend"
    >
      <span className="inline-flex items-center gap-1.5">
        <span className="h-2.5 w-2.5 rounded-full bg-sky-600" aria-hidden="true" />
        IT
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span className="h-2.5 w-2.5 rounded-full bg-amber-600" aria-hidden="true" />
        Logistics
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span className="h-2.5 w-2.5 rounded-full bg-slate-600" aria-hidden="true" />
        Other
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span className="h-2.5 w-2.5 rounded-full bg-violet-600" aria-hidden="true" />
        Uncertain
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span
          className="h-2.5 w-2.5 rounded-full border-2 border-slate-500 bg-white"
          aria-hidden="true"
        />
        Street / approximate
      </span>
    </div>
  );
}

export function MapPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const filters = useMemo(() => mapFiltersFromSearchParams(searchParams), [searchParams]);
  const queryString = useMemo(() => mapQueryString(filters), [filters]);
  const selectedCompanyId = useMemo(() => companyIdFromSearchParams(searchParams), [searchParams]);
  const activeFilterCount = countActiveMapFilters(filters);

  const mapRef = useRef<MapViewHandle | null>(null);

  const updateFilters = useCallback(
    (patch: Partial<MapFilterState>, options: { replace?: boolean } = {}) => {
      setSearchParams(
        (previous) => {
          const next: MapFilterState = { ...mapFiltersFromSearchParams(previous), ...patch };
          return mapFiltersToSearchParams(next, companyIdFromSearchParams(previous));
        },
        { replace: options.replace ?? false },
      );
    },
    [setSearchParams],
  );

  const handleSelectCompany = useCallback(
    (companyId: number | null) => {
      setSearchParams(
        (previous) => mapFiltersToSearchParams(mapFiltersFromSearchParams(previous), companyId),
        { replace: true },
      );
    },
    [setSearchParams],
  );

  // Search input is debounced before it is committed to the URL.
  const [searchInput, setSearchInput] = useState(filters.q);
  const debouncedSearch = useDebouncedValue(searchInput, 350);
  const lastDebouncedRef = useRef(debouncedSearch);

  useEffect(() => {
    setSearchInput(filters.q);
  }, [filters.q]);

  useEffect(() => {
    if (lastDebouncedRef.current === debouncedSearch) {
      return;
    }
    lastDebouncedRef.current = debouncedSearch;
    const next = debouncedSearch.trim();
    if (next !== filters.q) {
      updateFilters({ q: next }, { replace: true });
    }
  }, [debouncedSearch, filters.q, updateFilters]);

  const resetFilters = useCallback(() => {
    setSearchInput("");
    setSearchParams(mapFiltersToSearchParams(DEFAULT_MAP_FILTERS, selectedCompanyId), {
      replace: true,
    });
  }, [selectedCompanyId, setSearchParams]);

  const mapQuery = useQuery({
    queryKey: ["map", queryString],
    queryFn: () =>
      apiFetch<MapResponse>(`/companies/map${queryString ? `?${queryString}` : ""}`),
    placeholderData: keepPreviousData,
  });

  const districtsQuery = useQuery({
    queryKey: ["districts", "geojson"],
    queryFn: () => apiFetch<DistrictFeatureCollection>("/districts/geojson"),
    staleTime: 5 * 60_000,
  });

  const items = mapQuery.data?.items ?? EMPTY_POINTS;
  const total = mapQuery.data?.total ?? 0;
  const truncated = mapQuery.data?.truncated ?? false;
  const selectedDistrictId = filters.district_id ? Number(filters.district_id) : null;
  const selectedInData =
    selectedCompanyId !== null && items.some((item) => item.id === selectedCompanyId);

  const districtOptions = useMemo(() => {
    const features = districtsQuery.data?.features ?? [];
    return features
      .map((feature) => ({
        id: String(feature.properties.id),
        name: feature.properties.name,
        count: feature.properties.company_count,
      }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [districtsQuery.data]);

  // Clear a URL company selection that is no longer present in the mapped results.
  useEffect(() => {
    if (selectedCompanyId === null) {
      return;
    }
    if (mapQuery.isPending || mapQuery.isPlaceholderData || !mapQuery.data) {
      return;
    }
    if (mapQuery.data.items.some((item) => item.id === selectedCompanyId)) {
      return;
    }
    setSearchParams(
      (previous) => {
        if (companyIdFromSearchParams(previous) !== selectedCompanyId) {
          return previous;
        }
        return mapFiltersToSearchParams(mapFiltersFromSearchParams(previous), null);
      },
      { replace: true },
    );
  }, [
    selectedCompanyId,
    mapQuery.isPending,
    mapQuery.isPlaceholderData,
    mapQuery.data,
    setSearchParams,
  ]);

  // Fit the viewport to the active result set whenever the filters change.
  useEffect(() => {
    if (!mapQuery.data || mapQuery.isPlaceholderData) {
      return;
    }
    mapRef.current?.fitToPoints();
  }, [queryString, mapQuery.data, mapQuery.isPlaceholderData]);

  // Focus the selected company on the map when it is selected from the list or URL.
  useEffect(() => {
    if (selectedCompanyId === null || !selectedInData) {
      return;
    }
    mapRef.current?.focusCompany(selectedCompanyId);
  }, [selectedCompanyId, selectedInData]);

  useEffect(() => {
    if (selectedCompanyId === null) {
      return;
    }
    const element = document.getElementById(`map-company-${selectedCompanyId}`);
    element?.scrollIntoView?.({ block: "nearest" });
  }, [selectedCompanyId]);

  const handleListSelect = (companyId: number) => {
    if (selectedCompanyId === companyId) {
      mapRef.current?.focusCompany(companyId);
      return;
    }
    handleSelectCompany(companyId);
  };

  const directoryParams = mapFiltersToSearchParams(filters).toString();
  const directoryUrl = directoryParams ? `/companies?${directoryParams}` : "/companies";

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Map view</h1>
          <p className="mt-1 max-w-3xl text-sm text-muted-foreground">
            Explore mapped IT and Transportation &amp; Logistics companies across Novi Sad. District
            boundaries and company positions come from OpenStreetMap data; street and approximate
            positions are shown as hollow markers.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link to={directoryUrl} className={buttonClassName({ variant: "outline" })}>
            <Building2 className="h-4 w-4" />
            Open directory
          </Link>
        </div>
      </div>

      <Card>
        <div className="space-y-3 p-4">
          <div className="flex flex-col gap-3 xl:flex-row xl:items-end">
            <Field label="Search" htmlFor="map-search" className="min-w-[220px] xl:flex-1">
              <div className="relative">
                <Search
                  className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
                  aria-hidden="true"
                />
                <TextInput
                  id="map-search"
                  type="search"
                  value={searchInput}
                  onChange={(event) => setSearchInput(event.target.value)}
                  placeholder="Company name or address"
                  className="pl-8"
                  autoComplete="off"
                />
              </div>
            </Field>

            <div className="grid flex-1 grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
              <Field label="Category" htmlFor="map-category">
                <Select
                  id="map-category"
                  value={filters.category}
                  onChange={(event) => updateFilters({ category: event.target.value })}
                >
                  <option value="">Any category</option>
                  {CATEGORIES.map((category) => (
                    <option key={category} value={category}>
                      {categoryLabel(category)}
                    </option>
                  ))}
                </Select>
              </Field>

              <Field label="District" htmlFor="map-district">
                <Select
                  id="map-district"
                  value={filters.district_id}
                  onChange={(event) => updateFilters({ district_id: event.target.value })}
                >
                  <option value="">All districts</option>
                  {districtOptions.map((district) => (
                    <option key={district.id} value={district.id}>
                      {district.name} ({district.count})
                    </option>
                  ))}
                </Select>
              </Field>

              <Field label="Verification" htmlFor="map-verification">
                <Select
                  id="map-verification"
                  value={filters.verification_status}
                  onChange={(event) =>
                    updateFilters({ verification_status: event.target.value })
                  }
                >
                  <option value="">Any status</option>
                  {VERIFICATION_STATUSES.map((status) => (
                    <option key={status} value={status}>
                      {verificationLabel(status)}
                    </option>
                  ))}
                </Select>
              </Field>

              <Field label="Has email" htmlFor="map-has-email">
                <Select
                  id="map-has-email"
                  value={filters.has_email}
                  onChange={(event) =>
                    updateFilters({ has_email: event.target.value as MapFilterState["has_email"] })
                  }
                >
                  {TRI_STATE_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </Select>
              </Field>

              <Field label="Has website" htmlFor="map-has-website">
                <Select
                  id="map-has-website"
                  value={filters.has_website}
                  onChange={(event) =>
                    updateFilters({
                      has_website: event.target.value as MapFilterState["has_website"],
                    })
                  }
                >
                  {TRI_STATE_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </Select>
              </Field>

              <Field label="Needs review" htmlFor="map-needs-review">
                <Select
                  id="map-needs-review"
                  value={filters.needs_review}
                  onChange={(event) =>
                    updateFilters({
                      needs_review: event.target.value as MapFilterState["needs_review"],
                    })
                  }
                >
                  {TRI_STATE_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {activeFilterCount > 0 && (
              <>
                <Badge tone="indigo">
                  {activeFilterCount} active {activeFilterCount === 1 ? "filter" : "filters"}
                </Badge>
                <Button variant="ghost" size="sm" onClick={resetFilters}>
                  <RotateCcw className="h-3.5 w-3.5" />
                  Reset filters
                </Button>
              </>
            )}
          </div>

          {districtsQuery.isError && (
            <Banner
              tone="warning"
              title="District boundaries unavailable"
              action={
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => void districtsQuery.refetch()}
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Retry
                </Button>
              }
            >
              {getErrorMessage(districtsQuery.error)}. Company markers and map filters still work,
              but district outlines and the district list may be missing.
            </Banner>
          )}
        </div>
      </Card>

      {mapQuery.isPending ? (
        <LoadingState label="Loading map points…" />
      ) : mapQuery.isError ? (
        <ErrorState
          message={getErrorMessage(mapQuery.error)}
          onRetry={() => void mapQuery.refetch()}
        />
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <Badge tone="sky">
                {total} mapped {total === 1 ? "company" : "companies"}
              </Badge>
              {activeFilterCount > 0 && (
                <span className="text-xs text-muted-foreground">
                  Matching {activeFilterCount} active {activeFilterCount === 1 ? "filter" : "filters"}
                </span>
              )}
              {mapQuery.isFetching && (
                <span className="text-xs text-muted-foreground" role="status">
                  Updating map…
                </span>
              )}
            </div>
            <MapLegend />
          </div>

          {truncated && (
            <Banner tone="warning" title="Map results truncated">
              Showing the first {items.length} of {total} mapped companies returned by the map API.
              Narrow the filters to see the remaining records.
            </Banner>
          )}

          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
            <Card className="overflow-hidden">
              <MapView
                ref={mapRef}
                points={items}
                districts={districtsQuery.data ?? null}
                selectedCompanyId={selectedInData ? selectedCompanyId : null}
                selectedDistrictId={selectedDistrictId}
                onSelectCompany={handleSelectCompany}
                className="h-[420px] w-full lg:h-[640px]"
              />
            </Card>

            <Card className="flex max-h-[640px] flex-col overflow-hidden">
              <div className="flex items-start justify-between gap-2 border-b border-border px-4 py-3">
                <div>
                  <h2 className="text-sm font-semibold tracking-tight">Mapped companies</h2>
                  <p className="mt-0.5 text-[11px] text-muted-foreground">
                    Pick a company to focus its marker. Click a marker for details.
                  </p>
                </div>
                {selectedInData && (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => handleSelectCompany(null)}
                    className="shrink-0"
                  >
                    Clear selection
                  </Button>
                )}
              </div>

              {items.length === 0 ? (
                <div className="p-4">
                  <EmptyState
                    icon={<MapPin className="h-5 w-5" />}
                    title={
                      activeFilterCount > 0
                        ? "No mapped companies match these filters"
                        : "No mapped companies yet"
                    }
                    description={
                      activeFilterCount > 0
                        ? "Try broadening the search or resetting the map filters."
                        : "Open a company profile to geocode its address or enter coordinates manually, then it will appear here."
                    }
                    action={
                      activeFilterCount > 0 ? (
                        <Button variant="outline" onClick={resetFilters}>
                          <RotateCcw className="h-4 w-4" />
                          Reset filters
                        </Button>
                      ) : (
                        <Link to="/companies" className={buttonClassName({ variant: "outline" })}>
                          <Building2 className="h-4 w-4" />
                          Open directory
                        </Link>
                      )
                    }
                    className="border-0 py-6"
                  />
                </div>
              ) : (
                <ul
                  className="flex-1 divide-y divide-border/70 overflow-y-auto"
                  aria-label="Mapped companies"
                >
                  {items.map((company) => {
                    const isSelected = company.id === selectedCompanyId;
                    const approximate = isApproximateLocation(company.location_accuracy);
                    const markerColor = mapPointColor(company.category);
                    const contacts = [company.primary_email, company.primary_phone]
                      .filter(Boolean)
                      .join(" · ");
                    return (
                      <li
                        key={company.id}
                        id={`map-company-${company.id}`}
                        className={cn(
                          "flex items-start gap-2 px-4 py-3 transition-colors",
                          isSelected ? "bg-accent/60" : "hover:bg-muted/40",
                        )}
                      >
                        <button
                          type="button"
                          onClick={() => handleListSelect(company.id)}
                          aria-pressed={isSelected}
                          aria-label={`Focus ${company.name} on map`}
                          className="flex min-w-0 flex-1 items-start gap-2 text-left"
                        >
                          <span
                            className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center"
                            aria-hidden="true"
                          >
                            <span
                              className={cn(
                                "h-3 w-3 rounded-full border-2",
                                !approximate && "border-white",
                              )}
                              style={
                                approximate
                                  ? { borderColor: markerColor, backgroundColor: "#ffffff" }
                                  : { backgroundColor: markerColor, borderColor: "#ffffff" }
                              }
                            />
                          </span>
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-sm font-medium text-foreground">
                              {company.name}
                            </span>
                            <span className="mt-1 flex flex-wrap items-center gap-1">
                              <CategoryBadge
                                category={company.category}
                                label={company.category_label}
                              />
                              <VerificationBadge status={company.verification_status} />
                              {approximate && <Badge tone="violet">Approx.</Badge>}
                              {company.needs_review && <Badge tone="amber">Needs review</Badge>}
                            </span>
                            <span className="mt-1 block text-xs leading-5 text-muted-foreground">
                              {company.address ?? "No address"}
                              {company.district_name ? ` · ${company.district_name}` : ""}
                            </span>
                            {contacts && (
                              <span className="mt-0.5 block truncate text-[11px] text-muted-foreground">
                                {contacts}
                              </span>
                            )}
                          </span>
                        </button>
                        <Link
                          to={`/companies/${company.id}`}
                          aria-label={`Open profile for ${company.name}`}
                          title="Open company profile"
                          className="mt-0.5 rounded p-1 text-muted-foreground transition hover:bg-muted hover:text-primary"
                        >
                          <ExternalLink className="h-3.5 w-3.5" />
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              )}
            </Card>
          </div>

          <p className="text-[11px] leading-4 text-muted-foreground">
            Company markers use coordinates stored in the workspace. Geocoded matches are treated
            conservatively: only exact or building-level matches are shown as solid markers, while
            street, approximate and unknown matches stay hollow. Districts are assigned in PostGIS
            from the coordinates and OSM district boundaries.
          </p>
        </>
      )}
    </div>
  );
}
