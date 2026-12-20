import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";
import { DiscoveryPage } from "@/pages/DiscoveryPage";
import type {
  DiscoveryRunDetail,
  DiscoverySourceRead,
  DiscoveryStepRead,
} from "@/types";

const sources: DiscoverySourceRead[] = [
  {
    adapter_id: "openstreetmap",
    source_name: "OpenStreetMap",
    display_name: "OpenStreetMap via Overpass API",
    source_type: "osm",
    description: "Public map data queried through the Overpass API.",
    what_collected: "Named businesses tagged with IT or logistics categories.",
    origin: "Public Overpass endpoints.",
    access_requirements: "None; keyless.",
    limitations: "Community-maintained coverage and tagging vary.",
    rate_limits: "Retries with exponential backoff and polite pacing.",
    source_url: "https://www.openstreetmap.org",
    terms_url: "https://www.openstreetmap.org/copyright",
    is_available: true,
    availability_note: null,
  },
  {
    adapter_id: "apr",
    source_name: "APR - Serbian Business Registers Agency",
    display_name: "APR Open Data (Serbian Business Registers Agency)",
    source_type: "apr",
    description: "Official keyless monthly open data snapshot from the business register.",
    what_collected: "Registered legal entities with activity codes in Novi Sad.",
    origin: "Official APR open data JSON snapshot.",
    access_requirements: "None; keyless.",
    limitations: "No contacts or coordinates; category comes from activity codes.",
    rate_limits: "Retries with exponential backoff and polite pacing.",
    source_url: "https://apr.gov.rs",
    terms_url: "https://apr.gov.rs",
    is_available: true,
    availability_note: null,
  },
  {
    adapter_id: "public_directory",
    source_name: "Public business directory",
    display_name: "Public business directory (not configured)",
    source_type: "directory",
    description: "Placeholder for permitted public directory adapters.",
    what_collected: "Nothing yet.",
    origin: "Not configured.",
    access_requirements: "Requires a permitted source to be added.",
    limitations: "The app never scrapes directories.",
    rate_limits: "Not applicable.",
    source_url: null,
    terms_url: null,
    is_available: false,
    availability_note: "No permitted directory is configured; nothing is scraped.",
  },
  {
    adapter_id: "fixture",
    source_name: "Test fixture (tests/E2E only)",
    display_name: "Test fixture (synthetic data, tests/E2E only)",
    source_type: "fixture",
    description: "Synthetic fixture records for tests and explicitly enabled E2E runs.",
    what_collected: "Synthetic companies and contacts with .example domains.",
    origin: "Local fixture file bundled with the repository.",
    access_requirements: "Must be explicitly enabled with ENABLE_FIXTURE_SOURCE=true.",
    limitations: "Synthetic data only; never real business data.",
    rate_limits: "Not applicable.",
    source_url: null,
    terms_url: null,
    is_available: true,
    availability_note: null,
  },
];

function step(overrides: Partial<DiscoveryStepRead> = {}): DiscoveryStepRead {
  return {
    id: 1,
    source_name: "Test fixture (tests/E2E only)",
    adapter_id: "fixture",
    display_name: "Test fixture (synthetic data, tests/E2E only)",
    status: "completed",
    attempts: 1,
    started_at: "2026-12-19T10:00:00Z",
    completed_at: "2026-12-19T10:00:04Z",
    discovered_count: 3,
    new_count: 3,
    updated_count: 0,
    duplicate_count: 0,
    ignored_count: 0,
    failed_count: 0,
    error_message: null,
    ...overrides,
  };
}

function makeRun(overrides: Partial<DiscoveryRunDetail> = {}): DiscoveryRunDetail {
  return {
    id: 12,
    run_name: "Fixture discovery",
    target_city: "Novi Sad",
    selected_categories: ["it", "logistics"],
    selected_sources: ["fixture"],
    options: { geographic_scope: "city" },
    status: "completed",
    progress: {
      stage: "completed",
      total_sources: 1,
      completed_sources: 1,
      failed_sources: 0,
      processed_sources: 1,
      processed_records: 3,
      current_source: null,
      warnings: ["Fixture data is synthetic and must not be used as real business data."],
      errors: [],
      message: "Run completed.",
    },
    started_at: "2026-12-19T10:00:00Z",
    completed_at: "2026-12-19T10:00:05Z",
    created_at: "2026-12-19T09:59:58Z",
    updated_at: "2026-12-19T10:00:05Z",
    discovered_count: 3,
    new_company_count: 3,
    updated_company_count: 0,
    duplicate_count: 0,
    failed_count: 0,
    ignored_count: 0,
    error_summary: null,
    cancel_requested: false,
    can_retry: false,
    can_cancel: false,
    steps: [step()],
    companies: [
      {
        company_id: 101,
        name: "Fixture Softver Studio DOO (synthetic)",
        category: "it",
        category_label: "IT",
        city: "Novi Sad",
        website: "https://fixture-softver.example",
        verification_status: "discovered",
        data_quality_score: 61,
        needs_review: false,
        is_new: true,
        enrichment_status: "source_ingested",
        enrichment_error: null,
        enriched_at: null,
        linked_at: "2026-12-19T10:00:02Z",
      },
    ],
    ...overrides,
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

let fetchMock: Mock;
let runsState: DiscoveryRunDetail[] = [];
let runsError: string | null = null;
let createError: string | null = null;

function installFetch() {
  fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();

    if (url.includes("/api/discovery/sources") && method === "GET") {
      return jsonResponse(sources);
    }

    if (method === "GET" && url.includes("/api/discovery/runs?")) {
      if (runsError) {
        return jsonResponse(
          { error: { code: "internal_error", message: runsError } },
          500,
        );
      }
      const params = new URLSearchParams(url.split("?")[1] ?? "");
      const status = params.get("status");
      const items = status ? runsState.filter((run) => run.status === status) : runsState;
      return jsonResponse({
        items,
        total: items.length,
        page: 1,
        page_size: 10,
        pages: items.length > 0 ? 1 : 0,
      });
    }

    const detailMatch = /\/api\/discovery\/runs\/(\d+)$/.exec(url);
    if (detailMatch && method === "GET") {
      const run = runsState.find((item) => item.id === Number(detailMatch[1]));
      if (run) {
        return jsonResponse(run);
      }
      return jsonResponse({ error: { code: "not_found", message: "Run not found" } }, 404);
    }

    if (url.endsWith("/api/discovery/runs") && method === "POST") {
      if (createError) {
        return jsonResponse(
          { error: { code: "queue_unavailable", message: createError } },
          503,
        );
      }
      const body = JSON.parse(String(init?.body ?? "{}")) as {
        run_name: string;
        categories: Array<"it" | "logistics">;
        selected_sources: string[];
        options: Record<string, unknown>;
      };
      const created = makeRun({
        id: 99,
        run_name: body.run_name,
        selected_categories: body.categories,
        selected_sources: body.selected_sources,
        options: body.options,
        status: "completed",
        discovered_count: 2,
        new_company_count: 2,
        steps: [
          step({
            id: 2,
            discovered_count: 2,
            new_count: 2,
          }),
        ],
        companies: [
          {
            company_id: 202,
            name: "Created Discovery Company",
            category: "it",
            category_label: "IT",
            city: "Novi Sad",
            website: null,
            verification_status: "discovered",
            data_quality_score: 40,
            needs_review: false,
            is_new: true,
            enrichment_status: "source_ingested",
            enrichment_error: null,
            enriched_at: null,
            linked_at: "2026-12-19T11:00:00Z",
          },
        ],
      });
      runsState = [created, ...runsState];
      return jsonResponse(created, 201);
    }

    const actionMatch = /\/api\/discovery\/runs\/(\d+)\/(retry|cancel)$/.exec(url);
    if (actionMatch && method === "POST") {
      const id = Number(actionMatch[1]);
      const action = actionMatch[2];
      const current = runsState.find((item) => item.id === id) ?? makeRun({ id });
      let updated: DiscoveryRunDetail;
      if (action === "retry") {
        updated = makeRun({
          ...current,
          status: "completed",
          error_summary: null,
          failed_count: 0,
          can_retry: false,
          can_cancel: false,
          discovered_count: 4,
          new_company_count: 4,
          steps: current.steps.map((item) => ({
            ...item,
            status: "completed",
            attempts: item.attempts + 1,
            error_message: null,
            failed_count: 0,
          })),
        });
      } else {
        updated = makeRun({
          ...current,
          status: "cancelled",
          cancel_requested: true,
          can_cancel: false,
          can_retry: false,
          progress: {
            ...current.progress,
            stage: "cancelled",
            message: "Discovery run was cancelled before it started.",
          },
          steps: current.steps.map((item) => ({ ...item, status: "skipped" })),
        });
      }
      runsState = runsState.map((item) => (item.id === id ? updated : item));
      return jsonResponse(updated, action === "retry" ? 202 : 200);
    }

    return jsonResponse({ error: { code: "not_found", message: "Not found" } }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/discovery"]}>
        <Routes>
          <Route path="/discovery" element={<DiscoveryPage />} />
          <Route path="/companies/:companyId" element={<div>Company detail route</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function postCalls(path: string) {
  return fetchMock.mock.calls.filter(
    ([url, init]) =>
      String(url) === path && String((init as RequestInit | undefined)?.method) === "POST",
  );
}

beforeEach(() => {
  runsState = [makeRun()];
  runsError = null;
  createError = null;
  installFetch();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DiscoveryPage", () => {
  it("renders the source catalog and opens run details with linked companies", async () => {
    const user = userEvent.setup();
    renderPage();

    expect((await screen.findAllByText("Public business directory")).length).toBeGreaterThanOrEqual(1);
    expect(
      screen.getAllByText("No permitted directory is configured; nothing is scraped.").length,
    ).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("What is collected")).toHaveLength(sources.length);

    const runButton = await screen.findByRole("button", { name: /Fixture discovery/ });
    await user.click(runButton);

    const region = await screen.findByRole("region", { name: "Run detail" });
    expect(
      within(region).getByRole("link", { name: "Fixture Softver Studio DOO (synthetic)" }),
    ).toHaveAttribute("href", "/companies/101");
    expect(within(region).getAllByText("New").length).toBeGreaterThanOrEqual(1);
    expect(within(region).getByText(/1 of 1 sources processed/)).toBeInTheDocument();
    expect(
      within(region).getByText(
        "Fixture data is synthetic and must not be used as real business data.",
      ),
    ).toBeInTheDocument();
    expect(within(region).getAllByText("Completed").length).toBeGreaterThanOrEqual(1);
    expect(within(region).getByText("fixture-softver.example")).toBeInTheDocument();
  });

  it("submits a new discovery run with the selected categories, sources and options", async () => {
    const user = userEvent.setup();
    runsState = [];
    renderPage();

    const nameInput = await screen.findByLabelText(/Run name/);
    await waitFor(() => expect(nameInput).toHaveValue("Novi Sad discovery"));
    await user.clear(nameInput);
    await user.type(nameInput, "Custom run");

    const osm = screen.getByRole("checkbox", { name: "OpenStreetMap" });
    const apr = screen.getByRole("checkbox", { name: "APR - Serbian Business Registers Agency" });
    const directory = screen.getByRole("checkbox", { name: "Public business directory" });
    const fixture = screen.getByRole("checkbox", { name: "Test fixture (tests/E2E only)" });
    await waitFor(() => expect(osm).toBeChecked());
    expect(apr).toBeChecked();
    expect(directory).toBeDisabled();
    expect(directory).not.toBeChecked();
    expect(fixture).not.toBeChecked();

    await user.click(osm);
    await user.click(apr);
    await user.click(fixture);
    await user.click(screen.getByRole("checkbox", { name: /Transportation & logistics/ }));
    await user.selectOptions(screen.getByLabelText("Geographic scope"), "wider");
    await user.type(screen.getByLabelText("Max records per source"), "25");
    await user.click(screen.getByRole("button", { name: "Start discovery run" }));

    await screen.findByText(/Discovery run .*Custom run.* was created\./);
    const calls = postCalls("/api/discovery/runs");
    expect(calls).toHaveLength(1);
    const body = JSON.parse(String((calls[0][1] as RequestInit).body));
    expect(body).toEqual({
      run_name: "Custom run",
      target_city: "Novi Sad",
      categories: ["it"],
      selected_sources: ["fixture"],
      options: {
        geographic_scope: "wider",
        max_records_per_source: 25,
        enrich_websites: true,
      },
    });

    const region = await screen.findByRole("region", { name: "Run detail" });
    expect(within(region).getByText("Created Discovery Company")).toBeInTheDocument();
    expect(
      within(region).getByText("Test fixture (synthetic data, tests/E2E only)"),
    ).toBeInTheDocument();
  });

  it("allows disabling website enrichment when starting a discovery run", async () => {
    const user = userEvent.setup();
    runsState = [];
    renderPage();

    const enrichment = await screen.findByRole("checkbox", {
      name: /Scan official company websites for contacts/,
    });
    expect(enrichment).toBeChecked();
    await user.click(enrichment);
    expect(enrichment).not.toBeChecked();
    await user.click(screen.getByRole("button", { name: "Start discovery run" }));

    await screen.findByText(/Discovery run .* was created\./);
    const calls = postCalls("/api/discovery/runs");
    expect(calls).toHaveLength(1);
    const body = JSON.parse(String((calls[0][1] as RequestInit).body));
    expect(body.options).toEqual({
      geographic_scope: "city",
      enrich_websites: false,
    });
  });

  it("shows website enrichment progress counters and per-company outcomes", async () => {
    const user = userEvent.setup();
    runsState = [
      makeRun({
        id: 14,
        run_name: "Enriched run",
        status: "completed_with_errors",
        options: { geographic_scope: "city", enrich_websites: true },
        progress: {
          stage: "completed",
          total_sources: 1,
          completed_sources: 1,
          failed_sources: 0,
          processed_sources: 1,
          processed_records: 2,
          current_source: null,
          enrichment_enabled: true,
          enrichment_total: 2,
          enrichment_processed: 2,
          enrichment_completed: 1,
          enrichment_needs_review: 0,
          enrichment_failed: 1,
          enrichment_skipped: 0,
          current_enrichment: null,
          warnings: [],
          errors: ["Company X website could not be crawled."],
          message: "Website enrichment: 1 enriched, 0 need review, 1 failed, 0 skipped.",
        },
        error_summary: "Website enrichment had errors.",
        discovered_count: 2,
        new_company_count: 2,
        failed_count: 1,
        companies: [
          {
            company_id: 301,
            name: "Enriched Firma DOO",
            category: "it",
            category_label: "IT",
            city: "Novi Sad",
            website: "https://enriched.example",
            verification_status: "source_confirmed",
            data_quality_score: 78,
            needs_review: false,
            is_new: true,
            enrichment_status: "website_enriched",
            enrichment_error: null,
            enriched_at: "2026-12-19T10:00:04Z",
            linked_at: "2026-12-19T10:00:02Z",
          },
          {
            company_id: 302,
            name: "Broken Site DOO",
            category: "it",
            category_label: "IT",
            city: "Novi Sad",
            website: "https://broken.example",
            verification_status: "discovered",
            data_quality_score: 45,
            needs_review: false,
            is_new: true,
            enrichment_status: "website_failed",
            enrichment_error: "Website returned HTTP 404.",
            enriched_at: "2026-12-19T10:00:05Z",
            linked_at: "2026-12-19T10:00:03Z",
          },
        ],
      }),
    ];
    renderPage();

    await user.click(await screen.findByRole("button", { name: /Enriched run/ }));
    const region = await screen.findByRole("region", { name: "Run detail" });

    expect(
      within(region).getByText("Website enrichment: 2 of 2 companies processed"),
    ).toBeInTheDocument();
    expect(within(region).getByText("1 enriched")).toBeInTheDocument();
    expect(within(region).getByText("0 need review")).toBeInTheDocument();
    expect(within(region).getAllByText("1 failed").length).toBeGreaterThanOrEqual(1);
    expect(within(region).getByText("0 skipped")).toBeInTheDocument();
    expect(within(region).getByText(/website enrichment on/)).toBeInTheDocument();
    expect(within(region).getAllByText("Website enriched").length).toBeGreaterThanOrEqual(1);
    expect(within(region).getAllByText("Website failed").length).toBeGreaterThanOrEqual(1);
    expect(within(region).getByText("Website returned HTTP 404.")).toBeInTheDocument();
    expect(within(region).getByText("Company X website could not be crawled.")).toBeInTheDocument();
    expect(
      within(region).getByRole("progressbar", { name: "Website enrichment progress" }),
    ).toHaveAttribute("aria-valuenow", "100");
  });

  it("validates the form and shows server errors from run creation", async () => {
    const user = userEvent.setup();
    renderPage();

    const nameInput = await screen.findByLabelText(/Run name/);
    await user.clear(nameInput);
    await user.click(screen.getByRole("button", { name: "Start discovery run" }));
    expect(await screen.findByText("Enter a run name.")).toBeInTheDocument();
    expect(postCalls("/api/discovery/runs")).toHaveLength(0);

    await user.type(nameInput, "Failing run");
    createError = "The discovery run could not be queued for background execution.";
    await user.click(screen.getByRole("button", { name: "Start discovery run" }));

    expect(await screen.findByText("Discovery action failed")).toBeInTheDocument();
    expect(
      screen.getByText("The discovery run could not be queued for background execution."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Run detail" })).not.toBeInTheDocument();
  });

  it("retries failed sources and refreshes the selected run", async () => {
    const user = userEvent.setup();
    runsState = [
      makeRun({
        id: 12,
        run_name: "Partial run",
        status: "completed_with_errors",
        can_retry: true,
        failed_count: 1,
        error_summary: "OpenStreetMap: HTTP 502.",
        steps: [
          step({
            id: 3,
            source_name: "OpenStreetMap",
            adapter_id: "openstreetmap",
            display_name: "OpenStreetMap via Overpass API",
            status: "failed",
            failed_count: 1,
            discovered_count: 0,
            new_count: 0,
            error_message: "HTTP 502 from Overpass endpoint.",
          }),
        ],
      }),
    ];
    renderPage();

    await user.click(await screen.findByRole("button", { name: /Partial run/ }));
    const region = await screen.findByRole("region", { name: "Run detail" });
    expect(within(region).getByText("OpenStreetMap: HTTP 502.")).toBeInTheDocument();
    expect(
      within(region).getByText("HTTP 502 from Overpass endpoint."),
    ).toBeInTheDocument();

    await user.click(within(region).getByRole("button", { name: "Retry failed sources" }));

    expect(
      await screen.findByText("Retrying failed sources for run #12."),
    ).toBeInTheDocument();
    expect(postCalls("/api/discovery/runs/12/retry")).toHaveLength(1);
    await waitFor(() => {
      expect(
        within(screen.getByRole("region", { name: "Run detail" })).queryByRole("button", {
          name: "Retry failed sources",
        }),
      ).not.toBeInTheDocument();
    });
    expect(
      within(screen.getByRole("region", { name: "Run detail" })).queryByText(
        "HTTP 502 from Overpass endpoint.",
      ),
    ).not.toBeInTheDocument();
  });

  it("cancels a queued run and updates its status", async () => {
    const user = userEvent.setup();
    runsState = [
      makeRun({
        id: 12,
        run_name: "Queued run",
        status: "pending",
        can_cancel: true,
        can_retry: false,
        started_at: null,
        completed_at: null,
        discovered_count: 0,
        new_company_count: 0,
        steps: [
          step({
            status: "pending",
            started_at: null,
            completed_at: null,
            discovered_count: 0,
            new_count: 0,
          }),
        ],
        companies: [],
        progress: {
          stage: "queued",
          total_sources: 1,
          completed_sources: 0,
          failed_sources: 0,
          processed_sources: 0,
          processed_records: 0,
          current_source: null,
          warnings: [],
          errors: [],
          message: "Run queued; waiting for a background worker.",
        },
      }),
    ];
    renderPage();

    await user.click(await screen.findByRole("button", { name: /Queued run/ }));
    const region = await screen.findByRole("region", { name: "Run detail" });
    await user.click(within(region).getByRole("button", { name: "Cancel run" }));

    expect(await screen.findByText("Discovery run #12 was cancelled.")).toBeInTheDocument();
    expect(postCalls("/api/discovery/runs/12/cancel")).toHaveLength(1);
    await waitFor(() => {
      const updated = screen.getByRole("region", { name: "Run detail" });
      expect(within(updated).getAllByText("Cancelled").length).toBeGreaterThanOrEqual(1);
      expect(
        within(updated).getByText("Discovery run was cancelled before it started."),
      ).toBeInTheDocument();
      expect(
        within(updated).queryByRole("button", { name: "Cancel run" }),
      ).not.toBeInTheDocument();
    });
  });

  it("shows a run-list error while keeping the source catalog usable", async () => {
    const user = userEvent.setup();
    runsError = "Database unavailable";
    renderPage();

    expect(await screen.findByText("Database unavailable")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "OpenStreetMap" })).toBeChecked();
    expect(screen.getByRole("button", { name: "Start discovery run" })).toBeEnabled();

    runsError = null;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("button", { name: /Fixture discovery/ }),
    ).toBeInTheDocument();
  });

  it("filters the run list by status through the API", async () => {
    const user = userEvent.setup();
    runsState = [
      makeRun(),
      makeRun({
        id: 13,
        run_name: "Failed run",
        status: "failed",
        can_retry: true,
        error_summary: "All sources failed.",
      }),
    ];
    renderPage();

    await screen.findByRole("button", { name: /Fixture discovery/ });
    await user.selectOptions(screen.getByLabelText("Run status filter"), "failed");

    await waitFor(() => {
      const requested = fetchMock.mock.calls.some(([url]) =>
        String(url).includes("/api/discovery/runs?page=1&page_size=10&status=failed"),
      );
      expect(requested).toBe(true);
    });
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: /Fixture discovery/ })).not.toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: /Failed run/ })).toBeInTheDocument();
  });
});
