import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";
import { WebsiteEnrichmentCard } from "@/components/WebsiteEnrichmentCard";
import type { WebsiteEnrichmentJob } from "@/types";

function makeJob(overrides: Partial<WebsiteEnrichmentJob> = {}): WebsiteEnrichmentJob {
  return {
    id: 7,
    company_id: 5,
    requested_url: null,
    website_url: "https://firma.example",
    website_domain: "firma.example",
    status: "completed",
    pages_fetched: 2,
    identity_matched: true,
    identity_evidence: {
      matched: true,
      score: 0.8,
      notes: ["Matched company name tokens on the homepage."],
    },
    summary: {
      website_url: "https://firma.example",
      website_domain: "firma.example",
      pages_fetched: 2,
      pages: [
        {
          url: "https://firma.example/",
          title: "Firma Softver DOO",
          status_code: 200,
          email_count: 1,
          phone_count: 0,
          social_count: 1,
        },
        {
          url: "https://firma.example/kontakt",
          title: "Kontakt",
          status_code: 200,
          email_count: 1,
          phone_count: 0,
          social_count: 1,
        },
      ],
      identity_matched: true,
      identity_score: 0.8,
      source_linked: true,
      company_fields_updated: ["description", "address", "verification_status"],
      contacts_added: 2,
      contacts_added_by_type: { email: 1, linkedin: 1 },
      contacts_upgraded: 1,
      contacts_unchanged: 0,
      contacts_processed: 3,
      contacts: [
        {
          contact_type: "email",
          value: "office@firma.example",
          normalized_value: "office@firma.example",
          verification_status: "source_confirmed",
          source_url: "https://firma.example/kontakt",
          outcome: "added",
        },
        {
          contact_type: "linkedin",
          value: "https://www.linkedin.com/company/firma",
          normalized_value: "https://www.linkedin.com/company/firma",
          verification_status: "needs_review",
          source_url: "https://firma.example/kontakt",
          outcome: "upgraded",
        },
      ],
    },
    warnings: ["Social profile https://facebook.com/unrelated was marked for review."],
    error_code: null,
    error_message: null,
    origin: "company_detail",
    discovery_run_id: null,
    started_at: "2026-12-19T10:00:00Z",
    completed_at: "2026-12-19T10:00:04Z",
    created_at: "2026-12-19T09:59:58Z",
    updated_at: "2026-12-19T10:00:04Z",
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
let jobsState: WebsiteEnrichmentJob[] = [];
let postHandler: (body: Record<string, unknown>) => Response;

function installFetch() {
  fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    if (url === "/api/companies/5/website-enrichment" && method === "GET") {
      return jsonResponse(jobsState);
    }
    if (url === "/api/companies/5/website-enrichment" && method === "POST") {
      const body = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
      return postHandler(body);
    }
    return jsonResponse({ error: { code: "not_found", message: "Not found" } }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
}

function renderCard(companyWebsite: string | null = "https://firma.example") {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <WebsiteEnrichmentCard companyId={5} companyWebsite={companyWebsite} />
    </QueryClientProvider>,
  );
}

function postCalls() {
  return fetchMock.mock.calls.filter(
    ([url, init]) =>
      String(url) === "/api/companies/5/website-enrichment" &&
      String((init as RequestInit | undefined)?.method) === "POST",
  );
}

beforeEach(() => {
  jobsState = [];
  postHandler = () => jsonResponse({ error: { code: "not_found", message: "No handler" } }, 404);
  installFetch();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("WebsiteEnrichmentCard", () => {
  it("submits a scan for the stored website and shows extracted contacts with provenance", async () => {
    const user = userEvent.setup();
    postHandler = () => {
      const job = makeJob();
      jobsState = [job];
      return jsonResponse(job, 202);
    };
    renderCard();

    expect(
      await screen.findByText("No website scan has been run for this company yet."),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Scan website" }));

    expect(await screen.findByText("Identity matched")).toBeInTheDocument();
    expect(screen.getByText("Completed")).toBeInTheDocument();
    expect(screen.getByText("2 added")).toBeInTheDocument();
    expect(screen.getByText("1 upgraded")).toBeInTheDocument();
    expect(screen.getByText("0 unchanged")).toBeInTheDocument();
    expect(screen.getByText("New contacts: 1 Email, 1 LinkedIn")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Company fields updated: Description, Address, Company verification status",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("office@firma.example")).toBeInTheDocument();
    expect(screen.getByText("https://www.linkedin.com/company/firma")).toBeInTheDocument();
    expect(
      screen.getByText("Social profile https://facebook.com/unrelated was marked for review."),
    ).toBeInTheDocument();
    expect(screen.getByText("Pages scanned (2)")).toBeInTheDocument();
    expect(screen.getAllByText("HTTP 200")).toHaveLength(2);

    const calls = postCalls();
    expect(calls).toHaveLength(1);
    expect(JSON.parse(String((calls[0][1] as RequestInit).body))).toEqual({});
    expect(screen.getByLabelText("Website URL (optional)")).toHaveValue("");
  });

  it("sends an explicit website URL and shows persisted crawl failures", async () => {
    const user = userEvent.setup();
    postHandler = () => {
      const job = makeJob({
        id: 8,
        requested_url: "https://bad.example",
        website_url: "https://bad.example",
        website_domain: "bad.example",
        status: "failed",
        pages_fetched: 0,
        identity_matched: null,
        identity_evidence: null,
        summary: null,
        warnings: [],
        error_code: "http_error",
        error_message: "Website returned HTTP 404 (Not Found).",
        completed_at: "2026-12-19T10:01:00Z",
      });
      jobsState = [job];
      return jsonResponse(job, 202);
    };
    renderCard();

    await screen.findByText("No website scan has been run for this company yet.");
    await user.type(screen.getByLabelText("Website URL (optional)"), " https://bad.example ");
    await user.click(screen.getByRole("button", { name: "Scan website" }));

    expect(await screen.findByText("Website returned HTTP 404 (Not Found).")).toBeInTheDocument();
    expect(screen.getByText("http_error")).toBeInTheDocument();
    expect(screen.getByText("Failed")).toBeInTheDocument();

    const calls = postCalls();
    expect(calls).toHaveLength(1);
    expect(JSON.parse(String((calls[0][1] as RequestInit).body))).toEqual({
      website_url: "https://bad.example",
    });
  });

  it("shows an active scan state and disables duplicate submissions", async () => {
    jobsState = [
      makeJob({
        status: "running",
        pages_fetched: 1,
        identity_matched: null,
        identity_evidence: null,
        summary: null,
        warnings: [],
        started_at: "2026-12-19T10:00:00Z",
        completed_at: null,
      }),
    ];
    renderCard();

    expect(
      await screen.findByText("Crawling the official website and extracting contacts…"),
    ).toBeInTheDocument();
    expect(screen.getByText("Scanning")).toBeInTheDocument();
    expect(screen.getByText("firma.example")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Scanning…" })).toBeDisabled();
    expect(screen.getByLabelText("Website URL (optional)")).toBeDisabled();
    expect(postCalls()).toHaveLength(0);
  });

  it("surfaces validation and queue errors returned by the API", async () => {
    const user = userEvent.setup();
    postHandler = () =>
      jsonResponse(
        {
          error: {
            code: "no_website",
            message: "Company has no official website to scan. Add a website URL first.",
          },
        },
        422,
      );
    renderCard(null);

    await screen.findByText("No website scan has been run for this company yet.");
    await user.click(screen.getByRole("button", { name: "Scan website" }));

    expect(await screen.findByText("Website scan could not start")).toBeInTheDocument();
    expect(
      screen.getByText("Company has no official website to scan. Add a website URL first."),
    ).toBeInTheDocument();
    await waitFor(() => expect(postCalls()).toHaveLength(1));
    expect(screen.getByText("No website scan has been run for this company yet.")).toBeInTheDocument();
  });
});
