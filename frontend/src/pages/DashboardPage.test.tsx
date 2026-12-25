import type { ReactNode } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";
import { DashboardPage } from "@/pages/DashboardPage";
import type {
  CompanySummary,
  DashboardSummary,
  DiscoveryHistory,
  DiscoveryRecentRun,
} from "@/types";

vi.mock("recharts", () => {
  const ChartBox = ({ children }: { children?: ReactNode }) => <div>{children}</div>;
  return {
    ResponsiveContainer: ChartBox,
    BarChart: ChartBox,
    Bar: ({ name }: { name?: string }) => <div data-testid={`bar-${name ?? "series"}`} />,
    XAxis: () => null,
    YAxis: () => null,
    CartesianGrid: () => null,
    Tooltip: () => null,
    Legend: () => null,
    Cell: () => null,
  };
});

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const recentCompany: CompanySummary = {
  id: 1,
  name: "Alfa Softver DOO",
  normalized_name: "alfa softver",
  category: "it",
  category_label: "IT",
  classification_confidence: 0.85,
  confidence_label: "high",
  classification_source: "rules",
  description: "Razvoj softvera",
  registration_number: null,
  tax_number: null,
  website: "https://alfasoft.rs",
  website_domain: "alfasoft.rs",
  address: "Bulevar Oslobođenja 12, Novi Sad",
  city: "Novi Sad",
  district_id: 1,
  district_name: "Centar",
  latitude: 45.2551,
  longitude: 19.8452,
  location_accuracy: "exact",
  location_source: "manual",
  normalized_address: null,
  geocoding_provider: null,
  geocoded_at: null,
  discovery_status: "manual",
  data_quality_score: 72.5,
  verification_status: "verified",
  last_verified_at: null,
  needs_review: false,
  review_reason: null,
  manual_fields: ["website"],
  merged_into_id: null,
  last_discovered_at: null,
  primary_email: "office@alfasoft.rs",
  primary_phone: "+381641000001",
  email_count: 1,
  phone_count: 1,
  has_email: true,
  has_phone: true,
  has_website: true,
  source_count: 1,
  created_at: "2026-12-18T10:00:00Z",
  updated_at: "2026-12-18T11:00:00Z",
};

const recentRun: DiscoveryRecentRun = {
  id: 11,
  run_name: "Nightly OSM sweep",
  status: "completed_with_errors",
  selected_sources: ["osm", "apr"],
  selected_categories: ["it", "logistics"],
  discovered_count: 3,
  new_company_count: 2,
  updated_company_count: 1,
  duplicate_count: 1,
  ignored_count: 0,
  failed_count: 1,
  error_summary: "APR timed out",
  started_at: "2026-12-24T09:59:00Z",
  completed_at: "2026-12-24T10:00:00Z",
  created_at: "2026-12-24T10:00:00Z",
};

function makeSummary(overrides: Partial<DashboardSummary> = {}): DashboardSummary {
  return {
    generated_at: "2026-12-25T12:00:00Z",
    total_companies: 3,
    it_companies: 1,
    logistics_companies: 1,
    companies_with_email: 2,
    companies_with_phone: 2,
    companies_with_website: 1,
    verified_companies: 1,
    needs_review_companies: 1,
    mapped_companies: 1,
    high_quality_companies: 1,
    medium_quality_companies: 1,
    low_quality_companies: 1,
    unassigned_companies: 1,
    pending_duplicates: 1,
    active_discovery_runs: 1,
    import_batches_count: 2,
    sources_count: 4,
    companies_by_category: [
      { category: "it", label: "IT", count: 1 },
      { category: "logistics", label: "Transportation & Logistics", count: 1 },
      { category: "other", label: "Other", count: 1 },
      { category: "uncertain", label: "Uncertain", count: 0 },
    ],
    companies_by_district: [
      { district_id: 1, name: "Centar", count: 2 },
      { district_id: 2, name: "Podbara", count: 1 },
    ],
    contact_completeness: [
      { key: "email", label: "Email", count: 2, total: 3, percentage: 66.7 },
      { key: "phone", label: "Phone", count: 2, total: 3, percentage: 66.7 },
      { key: "website", label: "Website", count: 1, total: 3, percentage: 33.3 },
      { key: "address", label: "Street address", count: 1, total: 3, percentage: 33.3 },
      { key: "location", label: "Coordinates", count: 1, total: 3, percentage: 33.3 },
      { key: "any_contact", label: "Any contact channel", count: 2, total: 3, percentage: 66.7 },
      { key: "email_and_phone", label: "Email and phone", count: 2, total: 3, percentage: 66.7 },
    ],
    recent_companies: [recentCompany],
    ...overrides,
  };
}

function makeHistory(overrides: Partial<DiscoveryHistory> = {}): DiscoveryHistory {
  return {
    generated_at: "2026-12-25T12:00:00Z",
    window_days: 30,
    totals: {
      runs: 3,
      completed: 1,
      completed_with_errors: 1,
      failed: 1,
      cancelled: 0,
      active: 0,
      discovered: 5,
      new_companies: 3,
      updated_companies: 1,
      duplicates: 1,
      ignored: 0,
      failed_items: 2,
    },
    timeline: [
      {
        date: "2026-12-24",
        runs: 2,
        completed: 1,
        completed_with_errors: 1,
        failed: 0,
        cancelled: 0,
        active: 0,
        discovered: 5,
        new_companies: 3,
        updated_companies: 1,
        duplicates: 1,
        ignored: 0,
        failed_items: 1,
      },
      {
        date: "2026-12-25",
        runs: 1,
        completed: 0,
        completed_with_errors: 0,
        failed: 1,
        cancelled: 0,
        active: 0,
        discovered: 0,
        new_companies: 0,
        updated_companies: 0,
        duplicates: 0,
        ignored: 0,
        failed_items: 1,
      },
    ],
    recent_runs: [recentRun],
    ...overrides,
  };
}

let fetchMock: Mock;

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route path="/" element={<DashboardPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function fetchUrls(): string[] {
  return fetchMock.mock.calls.map((call) => String(call[0]));
}

beforeEach(() => {
  fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url === "/api/dashboard/summary") {
      return jsonResponse(makeSummary());
    }
    if (url === "/api/dashboard/discovery-history?days=30&limit=8") {
      return jsonResponse(makeHistory());
    }
    return jsonResponse({ error: { code: "not_found", message: "Not found" } }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DashboardPage", () => {
  it("loads summary and discovery history from the dedicated endpoints", async () => {
    renderPage();

    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(new Set(fetchUrls())).toEqual(
      new Set(["/api/dashboard/summary", "/api/dashboard/discovery-history?days=30&limit=8"]),
    );
    expect(fetchUrls().filter((url) => url.includes("/api/companies"))).toEqual([]);
    expect(fetchUrls().filter((url) => url.includes("/api/duplicates"))).toEqual([]);
    expect(fetchUrls().filter((url) => url.includes("/api/sources"))).toEqual([]);

    const totalCard = screen.getByRole("link", { name: /Total companies/i });
    expect(within(totalCard).getByText("3")).toBeInTheDocument();
    expect(totalCard).toHaveAttribute("href", "/companies");

    const itCard = screen.getByRole("link", { name: /IT companies/i });
    expect(within(itCard).getByText("1")).toBeInTheDocument();
    expect(itCard).toHaveAttribute("href", "/companies?category=it");

    const logisticsCard = screen.getByRole("link", { name: /Transport & logistics/i });
    expect(logisticsCard).toHaveAttribute("href", "/companies?category=logistics");

    const verifiedCard = screen.getByRole("link", { name: /Verified companies/i });
    expect(within(verifiedCard).getByText("1")).toBeInTheDocument();
    expect(verifiedCard).toHaveAttribute("href", "/companies?verification_status=verified");

    const reviewCard = screen.getByRole("link", { name: /Needs review/i });
    expect(reviewCard).toHaveAttribute("href", "/companies?needs_review=true");

    const emailCard = screen.getByRole("link", { name: /With email/i });
    expect(within(emailCard).getByText("2")).toBeInTheDocument();
    expect(emailCard).toHaveAttribute("href", "/companies?has_email=true");

    const phoneCard = screen.getByRole("link", { name: /With phone/i });
    expect(phoneCard).toHaveAttribute("href", "/companies?has_phone=true");

    const websiteCard = screen.getByRole("link", { name: /With website/i });
    expect(websiteCard).toHaveAttribute("href", "/companies?has_website=true");

    expect(screen.getByRole("heading", { name: "Companies by category" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Companies by district" })).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Contact information completeness" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Discovery history" })).toBeInTheDocument();
    expect(screen.getAllByText("2/3 · 66.7%").length).toBeGreaterThan(0);
    expect(screen.getByText(/1 import batch|2 import batches/)).toBeInTheDocument();

    expect(screen.getByRole("link", { name: "Alfa Softver DOO" })).toHaveAttribute(
      "href",
      "/companies/1",
    );
    expect(screen.getByRole("link", { name: "Nightly OSM sweep" })).toBeInTheDocument();
    expect(screen.getByText("Completed with errors")).toBeInTheDocument();
    expect(screen.getByText("APR timed out")).toBeInTheDocument();
    expect(screen.getByText(/3 found/)).toBeInTheDocument();
    expect(screen.getByText("osm, apr")).toBeInTheDocument();
  });

  it("shows the empty-workspace guidance with import support", async () => {
    fetchMock.mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/dashboard/summary") {
        return jsonResponse(
          makeSummary({
            total_companies: 0,
            it_companies: 0,
            logistics_companies: 0,
            companies_with_email: 0,
            companies_with_phone: 0,
            companies_with_website: 0,
            verified_companies: 0,
            needs_review_companies: 0,
            mapped_companies: 0,
            high_quality_companies: 0,
            medium_quality_companies: 0,
            low_quality_companies: 0,
            unassigned_companies: 0,
            pending_duplicates: 0,
            active_discovery_runs: 0,
            import_batches_count: 0,
            sources_count: 4,
            companies_by_category: [
              { category: "it", label: "IT", count: 0 },
              { category: "logistics", label: "Transportation & Logistics", count: 0 },
              { category: "other", label: "Other", count: 0 },
              { category: "uncertain", label: "Uncertain", count: 0 },
            ],
            companies_by_district: [],
            contact_completeness: [
              { key: "email", label: "Email", count: 0, total: 0, percentage: 0 },
              { key: "phone", label: "Phone", count: 0, total: 0, percentage: 0 },
              { key: "website", label: "Website", count: 0, total: 0, percentage: 0 },
              { key: "address", label: "Street address", count: 0, total: 0, percentage: 0 },
              { key: "location", label: "Coordinates", count: 0, total: 0, percentage: 0 },
              { key: "any_contact", label: "Any contact channel", count: 0, total: 0, percentage: 0 },
              { key: "email_and_phone", label: "Email and phone", count: 0, total: 0, percentage: 0 },
            ],
            recent_companies: [],
          }),
        );
      }
      if (url === "/api/dashboard/discovery-history?days=30&limit=8") {
        return jsonResponse(
          makeHistory({
            totals: {
              runs: 0,
              completed: 0,
              completed_with_errors: 0,
              failed: 0,
              cancelled: 0,
              active: 0,
              discovered: 0,
              new_companies: 0,
              updated_companies: 0,
              duplicates: 0,
              ignored: 0,
              failed_items: 0,
            },
            timeline: [],
            recent_runs: [],
          }),
        );
      }
      return jsonResponse({ error: { code: "not_found", message: "Not found" } }, 404);
    });

    renderPage();

    expect(await screen.findByText("Your workspace is empty")).toBeInTheDocument();
    expect(screen.getByText(/CSV, JSON or XLSX/)).toBeInTheDocument();
    expect(screen.queryByText(/arrives in Phase 6/i)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Import a file/i })).toHaveAttribute("href", "/import");
    expect(screen.getAllByText("No companies yet.").length).toBeGreaterThan(0);
    expect(screen.getByText("No contact data yet.")).toBeInTheDocument();
    expect(screen.getByText(/No discovery runs recorded in the last 30 days/i)).toBeInTheDocument();
    expect(screen.getByText("No discovery runs in this window.")).toBeInTheDocument();
  });

  it("shows a retryable error when the summary request fails", async () => {
    const user = userEvent.setup();
    let summaryCalls = 0;
    fetchMock.mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/dashboard/summary") {
        summaryCalls += 1;
        if (summaryCalls === 1) {
          return jsonResponse(
            { error: { code: "internal_error", message: "Database unavailable" } },
            500,
          );
        }
        return jsonResponse(makeSummary());
      }
      if (url.includes("/api/dashboard/discovery-history")) {
        return jsonResponse(makeHistory());
      }
      return jsonResponse({ error: { code: "not_found", message: "Not found" } }, 404);
    });

    renderPage();

    expect(await screen.findByText("Database unavailable")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Dashboard" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Try again/i }));

    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
    expect(summaryCalls).toBe(2);
    expect(screen.queryByText("Database unavailable")).not.toBeInTheDocument();
  });

  it("isolates a discovery-history failure from the summary analytics", async () => {
    const user = userEvent.setup();
    let historyCalls = 0;
    fetchMock.mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/dashboard/summary") {
        return jsonResponse(makeSummary());
      }
      if (url.includes("/api/dashboard/discovery-history")) {
        historyCalls += 1;
        if (historyCalls === 1) {
          return jsonResponse(
            { error: { code: "service_unavailable", message: "Discovery history temporarily failed" } },
            503,
          );
        }
        return jsonResponse(makeHistory());
      }
      return jsonResponse({ error: { code: "not_found", message: "Not found" } }, 404);
    });

    renderPage();

    expect(await screen.findByRole("heading", { name: "Companies by category" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Total companies/i })).toBeInTheDocument();
    expect(await screen.findByText("Discovery history temporarily failed")).toBeInTheDocument();
    expect(screen.queryByText("Nightly OSM sweep")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Try again/i }));

    expect(await screen.findByText("Nightly OSM sweep")).toBeInTheDocument();
    expect(historyCalls).toBe(2);
    expect(fetchUrls().filter((url) => url === "/api/dashboard/summary")).toHaveLength(1);
    expect(screen.queryByText("Discovery history temporarily failed")).not.toBeInTheDocument();
  });
});
