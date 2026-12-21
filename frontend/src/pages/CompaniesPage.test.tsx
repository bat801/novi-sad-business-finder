import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";
import { CompaniesPage } from "@/pages/CompaniesPage";
import type { CompanySummary, DistrictRead, SourceRead } from "@/types";

const company: CompanySummary = {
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
  verification_status: "unverified",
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

const districts: DistrictRead[] = [
  {
    id: 1,
    name: "Centar",
    city: "Novi Sad",
    boundary_source: "test",
    has_boundary: true,
    company_count: 1,
  },
];

const sources: SourceRead[] = [
  {
    id: 1,
    name: "Manual entry",
    source_type: "manual",
    source_url: null,
    terms_url: null,
    reliability_level: "high",
    description: "Manually added records",
    company_count: 1,
  },
];

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

let fetchMock: Mock;

function renderPage(initialEntry: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route path="/companies" element={<CompaniesPage />} />
          <Route path="/companies/:companyId" element={<div>Company detail route</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function fetchUrls(): string[] {
  return fetchMock.mock.calls.map((call) => String(call[0]));
}

function companyFetchUrls(): string[] {
  return fetchUrls().filter((url) => url.includes("/api/companies?"));
}

beforeEach(() => {
  fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes("/api/duplicates")) {
      return jsonResponse([]);
    }
    if (url.includes("/api/districts")) {
      return jsonResponse(districts);
    }
    if (url.includes("/api/sources")) {
      return jsonResponse(sources);
    }
    if (url.includes("/api/companies?")) {
      return jsonResponse({ items: [company], total: 1, page: 1, page_size: 25, pages: 1 });
    }
    return jsonResponse({ error: { code: "not_found", message: "Not found" } }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("CompaniesPage", () => {
  it("restores filters from the URL and resets them", async () => {
    const user = userEvent.setup();
    renderPage("/companies?category=it&has_email=true");

    expect(await screen.findByRole("link", { name: "Alfa Softver DOO" })).toBeInTheDocument();
    expect(screen.getByLabelText("Category filter")).toHaveValue("it");
    expect(screen.getByLabelText("Has email filter")).toHaveValue("true");
    expect(screen.getByText("office@alfasoft.rs")).toBeInTheDocument();
    expect(screen.getByText("Centar")).toBeInTheDocument();
    expect(screen.getByText(/company found/)).toHaveTextContent("1 company found");

    const initialUrls = companyFetchUrls();
    expect(
      initialUrls.some(
        (url) => url.includes("category=it") && url.includes("has_email=true"),
      ),
    ).toBe(true);

    await user.click(screen.getByRole("button", { name: "Reset all filters" }));

    await waitFor(() => {
      expect(screen.getByLabelText("Category filter")).toHaveValue("");
      expect(screen.getByLabelText("Has email filter")).toHaveValue("");
    });
    await waitFor(() => {
      expect(
        companyFetchUrls().some(
          (url) => !url.includes("category=it") && !url.includes("has_email=true"),
        ),
      ).toBe(true);
    });
  });

  it("tracks row selection for exports", async () => {
    const user = userEvent.setup();
    renderPage("/companies");

    await screen.findByRole("link", { name: "Alfa Softver DOO" });
    expect(screen.getByRole("button", { name: "Export CSV" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export XLSX" })).toBeInTheDocument();

    await user.click(screen.getByRole("checkbox", { name: "Select Alfa Softver DOO" }));
    expect(screen.getByRole("button", { name: "Export selected CSV (1)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export selected XLSX (1)" })).toBeInTheDocument();

    await user.click(screen.getByRole("checkbox", { name: "Select all visible companies" }));
    expect(screen.getByRole("button", { name: "Export CSV" })).toBeInTheDocument();

    await user.click(screen.getByRole("checkbox", { name: "Select Alfa Softver DOO" }));
    expect(screen.getByRole("button", { name: "Export selected CSV (1)" })).toBeInTheDocument();
  });

  it("commits the debounced search text to the query", async () => {
    const user = userEvent.setup();
    renderPage("/companies");
    await screen.findByRole("link", { name: "Alfa Softver DOO" });

    await user.type(screen.getByLabelText("Search companies"), "alfa");
    await waitFor(
      () => {
        expect(companyFetchUrls().some((url) => url.includes("q=alfa"))).toBe(true);
      },
      { timeout: 2500 },
    );
  });

  it("shows an empty state when no companies match", async () => {
    fetchMock.mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/companies?")) {
        return jsonResponse({ items: [], total: 0, page: 1, page_size: 25, pages: 0 });
      }
      return jsonResponse([]);
    });
    renderPage("/companies?category=logistics");
    expect(await screen.findByText("No companies match the current filters")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reset all filters" })).toBeInTheDocument();
  });

  it("links to the map view preserving filters and selects a company row", async () => {
    renderPage("/companies?category=it&has_email=true");
    await screen.findByRole("link", { name: "Alfa Softver DOO" });

    const mapLink = screen.getByRole("link", { name: "View on map" });
    expect(mapLink).toHaveAttribute("href", "/map?category=it&has_email=true");

    const rowMapLink = screen.getByRole("link", { name: "Show Alfa Softver DOO on map" });
    expect(rowMapLink).toHaveAttribute(
      "href",
      "/map?category=it&has_email=true&company=1",
    );
  });
});
