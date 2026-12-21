import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";

vi.mock("maplibre-gl", () => import("@/test/maplibreMock"));

import { CompanyLocationCard } from "@/components/CompanyLocationCard";
import { formatDateTime } from "@/lib/format";
import { MAP_SOURCE_IDS } from "@/lib/map";
import { lastMap, mockMaps, resetMapMock } from "@/test/maplibreMock";
import type { CompanyDetail } from "@/types";

function makeCompany(overrides: Partial<CompanyDetail> = {}): CompanyDetail {
  return {
    id: 5,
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
    location_accuracy: "building",
    location_source: "geocoder:nominatim",
    normalized_address: "Bulevar Oslobođenja 12, Novi Sad, Serbia",
    geocoding_provider: "nominatim",
    geocoded_at: "2026-12-18T22:32:51Z",
    discovery_status: "discovered",
    data_quality_score: 72.5,
    verification_status: "source_confirmed",
    last_verified_at: null,
    needs_review: false,
    review_reason: null,
    manual_fields: [],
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
    updated_at: "2026-12-18T22:32:51Z",
    classification_signals: [],
    data_quality_breakdown: {},
    contacts: [],
    sources: [],
    verification_history: [],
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
let companyState: CompanyDetail;
let postHandler: (body: Record<string, unknown>) => Response;

function geocodeCalls(): Array<{ method: string | undefined; body: unknown }> {
  return fetchMock.mock.calls
    .filter((call) => String(call[0]) === "/api/companies/5/geocode")
    .map((call) => {
      const init = call[1] as RequestInit | undefined;
      return {
        method: init?.method,
        body: init?.body ? JSON.parse(String(init.body)) : undefined,
      };
    });
}

/**
 * Uses a live query so geocode mutations can update the record in place through the query cache,
 * mirroring how CompanyDetailPage renders the card.
 */
function LiveCard({ readOnly = false }: { readOnly?: boolean }) {
  const query = useQuery({
    queryKey: ["company", 5],
    queryFn: () => Promise.resolve(companyState),
    initialData: companyState,
    staleTime: Infinity,
  });
  return <CompanyLocationCard company={query.data} readOnly={readOnly} />;
}

function renderCard(
  overrides: Partial<CompanyDetail> = {},
  options: { readOnly?: boolean } = {},
) {
  companyState = makeCompany(overrides);
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const view = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <LiveCard readOnly={options.readOnly ?? false} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...view, queryClient };
}

beforeEach(() => {
  resetMapMock();
  companyState = makeCompany();
  postHandler = () => jsonResponse(companyState);

  fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    if (url === "/api/companies/5/geocode" && method === "POST") {
      const body = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
      return postHandler(body);
    }
    return jsonResponse({ error: { code: "not_found", message: "Not found" } }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("CompanyLocationCard", () => {
  it("shows location metadata, the mini map and geocodes into the live query", async () => {
    const user = userEvent.setup();
    const updated = makeCompany({
      latitude: 45.256,
      longitude: 19.846,
      district_name: "Grbavica",
      normalized_address: "Bulevar Oslobođenja 12, 21000 Novi Sad, Serbia",
      geocoded_at: "2026-12-20T09:15:00Z",
    });
    postHandler = (body) => {
      expect(body).toEqual({});
      companyState = updated;
      return jsonResponse(updated);
    };
    const { queryClient } = renderCard();

    expect(screen.getByRole("heading", { name: "Location" })).toBeInTheDocument();
    expect(screen.getByText("45.25510, 19.84520")).toBeInTheDocument();
    expect(screen.getByText("Building-level")).toBeInTheDocument();
    expect(screen.getByText("Centar")).toBeInTheDocument();
    expect(screen.getByText("Geocoder: Nominatim (OpenStreetMap)")).toBeInTheDocument();
    expect(screen.getByText("Nominatim (OpenStreetMap)")).toBeInTheDocument();
    expect(screen.getByText(formatDateTime("2026-12-18T22:32:51Z"))).toBeInTheDocument();
    expect(screen.getByText("Bulevar Oslobođenja 12, Novi Sad")).toBeInTheDocument();
    expect(screen.getByText("Bulevar Oslobođenja 12, Novi Sad, Serbia")).toBeInTheDocument();
    expect(screen.queryByText("Manual protected")).not.toBeInTheDocument();
    expect(screen.queryByText("Manually protected location")).not.toBeInTheDocument();
    expect(screen.queryByText("No address is stored for this company")).not.toBeInTheDocument();

    const osmLink = screen.getByRole("link", { name: "Open on OpenStreetMap" });
    expect(osmLink).toHaveAttribute(
      "href",
      "https://www.openstreetmap.org/?mlat=45.2551&mlon=19.8452#map=16/45.2551/19.8452",
    );
    expect(osmLink).toHaveAttribute("target", "_blank");

    const map = lastMap();
    expect(map.options.center).toEqual([19.8452, 45.2551]);
    expect(map.options.zoom).toBe(15);
    expect(map.sources[MAP_SOURCE_IDS.companies]?.data.features).toHaveLength(1);
    expect(map.sources[MAP_SOURCE_IDS.companies]?.data.features[0].geometry).toEqual({
      type: "Point",
      coordinates: [19.8452, 45.2551],
    });
    // The card's mini map fits to its single point and never opens the company popup.
    expect(map.easeTo).toHaveBeenLastCalledWith({
      center: [19.8452, 45.2551],
      zoom: 14,
      duration: 450,
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Geocode address" }));

    expect(
      await screen.findByText(
        "Location updated via Nominatim (OpenStreetMap) (building-level).",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Location updated")).toBeInTheDocument();
    expect(geocodeCalls()).toEqual([{ method: "POST", body: {} }]);

    expect(await screen.findByText("45.25600, 19.84600")).toBeInTheDocument();
    expect(screen.getByText("Grbavica")).toBeInTheDocument();
    expect(screen.getByText("Bulevar Oslobođenja 12, 21000 Novi Sad, Serbia")).toBeInTheDocument();
    expect(screen.getByText(formatDateTime("2026-12-20T09:15:00Z"))).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open on OpenStreetMap" })).toHaveAttribute(
      "href",
      "https://www.openstreetmap.org/?mlat=45.256&mlon=19.846#map=16/45.256/19.846",
    );

    expect(queryClient.getQueryData<CompanyDetail>(["company", 5])).toMatchObject({
      latitude: 45.256,
      longitude: 19.846,
      district_name: "Grbavica",
    });

    await waitFor(() => {
      const features = map.sources[MAP_SOURCE_IDS.companies].data.features;
      expect(features).toHaveLength(1);
      expect(features[0].geometry).toEqual({
        type: "Point",
        coordinates: [19.846, 45.256],
      });
      expect(map.easeTo).toHaveBeenLastCalledWith({
        center: [19.846, 45.256],
        zoom: 14,
        duration: 450,
      });
    });

    // Dismissing the success banner only removes the message.
    await user.click(screen.getByRole("button", { name: "Dismiss message" }));
    expect(screen.queryByText("Location updated")).not.toBeInTheDocument();
  });

  it("handles manual-protection conflicts, lets the user keep the manual location and supports explicit overwrite", async () => {
    const user = userEvent.setup();
    const geocoded = makeCompany({
      latitude: 45.2551,
      longitude: 19.8452,
      location_accuracy: "street",
      location_source: "geocoder:nominatim",
      manual_fields: [],
      normalized_address: "Bulevar Oslobođenja 12, Novi Sad, Serbia",
    });
    postHandler = (body) => {
      if (!body.overwrite_manual) {
        return jsonResponse(
          {
            error: {
              code: "location_manual_override",
              message:
                "Location was manually corrected and is protected from geocoding overwrite. Pass overwrite_manual=true to replace it.",
            },
          },
          409,
        );
      }
      companyState = geocoded;
      return jsonResponse(geocoded);
    };

    renderCard({
      latitude: 45.25,
      longitude: 19.84,
      location_accuracy: "exact",
      location_source: "manual",
      normalized_address: null,
      geocoding_provider: null,
      geocoded_at: null,
      manual_fields: ["location", "latitude", "longitude", "location_accuracy", "location_source"],
    });

    expect(screen.getByText("Manually protected location")).toBeInTheDocument();
    expect(screen.getByText("Manual protected")).toBeInTheDocument();
    expect(screen.getByText("Manual entry")).toBeInTheDocument();
    expect(screen.getByText("Exact coordinates")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Geocode address" }));

    expect(await screen.findByText("Location is manually protected")).toBeInTheDocument();
    expect(
      screen.getByText(/Location was manually corrected and is protected/),
    ).toBeInTheDocument();
    expect(screen.queryByText("Geocoding failed")).not.toBeInTheDocument();
    expect(screen.queryByText("Location updated")).not.toBeInTheDocument();
    expect(geocodeCalls().map((call) => call.body)).toEqual([{}]);
    expect(screen.getByText("45.25000, 19.84000")).toBeInTheDocument();

    // Keeping the manual location dismisses the conflict without any request.
    await user.click(screen.getByRole("button", { name: "Keep manual location" }));
    expect(screen.queryByText("Location is manually protected")).not.toBeInTheDocument();
    expect(screen.getByText("Manually protected location")).toBeInTheDocument();
    expect(geocodeCalls()).toHaveLength(1);

    // Retrying hits the protection again; explicit overwrite sends overwrite_manual=true.
    await user.click(screen.getByRole("button", { name: "Geocode address" }));
    expect(await screen.findByText("Location is manually protected")).toBeInTheDocument();
    expect(geocodeCalls().map((call) => call.body)).toEqual([{}, {}]);

    await user.click(screen.getByRole("button", { name: "Overwrite manual location" }));

    expect(
      await screen.findByText(
        "Location updated via Nominatim (OpenStreetMap) (street-level).",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText("Location is manually protected")).not.toBeInTheDocument();
    expect(screen.queryByText("Manually protected location")).not.toBeInTheDocument();
    expect(screen.queryByText("Manual protected")).not.toBeInTheDocument();
    expect(screen.getByText("45.25510, 19.84520")).toBeInTheDocument();
    expect(screen.getByText("Street-level")).toBeInTheDocument();
    expect(screen.getByText("Geocoder: Nominatim (OpenStreetMap)")).toBeInTheDocument();
    expect(geocodeCalls()).toEqual([
      { method: "POST", body: {} },
      { method: "POST", body: {} },
      { method: "POST", body: { overwrite_manual: true } },
    ]);
  });

  it("shows a geocoding error banner and clears it on dismiss", async () => {
    const user = userEvent.setup();
    postHandler = () =>
      jsonResponse(
        {
          error: {
            code: "geocoding_no_result",
            message: "Nominatim found no match for the company address.",
          },
        },
        422,
      );
    renderCard();

    await user.click(screen.getByRole("button", { name: "Geocode address" }));

    expect(await screen.findByText("Geocoding failed")).toBeInTheDocument();
    expect(
      screen.getByText("Nominatim found no match for the company address."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Location is manually protected")).not.toBeInTheDocument();
    expect(screen.queryByText("Location updated")).not.toBeInTheDocument();
    expect(screen.getByText("45.25510, 19.84520")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Dismiss message" }));
    expect(screen.queryByText("Geocoding failed")).not.toBeInTheDocument();
  });

  it("shows a placeholder without coordinates and disables geocoding without an address", () => {
    const { unmount } = renderCard({
      latitude: null,
      longitude: null,
      address: null,
      normalized_address: null,
      geocoding_provider: null,
      geocoded_at: null,
      location_accuracy: "unknown",
      location_source: null,
      district_id: null,
      district_name: null,
    });

    expect(screen.getByText("No coordinates recorded")).toBeInTheDocument();
    expect(screen.getByText("No coordinates")).toBeInTheDocument();
    expect(screen.getByText("Unknown")).toBeInTheDocument();
    expect(screen.getByText("No district assigned")).toBeInTheDocument();
    expect(screen.getByText("Not geocoded")).toBeInTheDocument();
    expect(screen.getByText("Never")).toBeInTheDocument();
    expect(screen.getByText("No address recorded")).toBeInTheDocument();
    expect(screen.getByText("Not available")).toBeInTheDocument();
    expect(
      screen.getByText(
        "No address is stored for this company. Add an address by editing the company before geocoding.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Geocode address" })).toBeDisabled();
    expect(screen.queryByRole("link", { name: "Open on OpenStreetMap" })).not.toBeInTheDocument();
    expect(mockMaps).toHaveLength(0);

    unmount();

    // Coordinates present but no address: geocoding stays disabled, map and OSM link still render.
    renderCard({ address: null });
    expect(screen.getByRole("button", { name: "Geocode address" })).toBeDisabled();
    expect(screen.getByText(/No address is stored for this company/)).toBeInTheDocument();
    expect(lastMap().sources[MAP_SOURCE_IDS.companies].data.features).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Open on OpenStreetMap" })).toBeInTheDocument();
  });

  it("renders merged records read-only while keeping location reference links", () => {
    renderCard(
      {
        merged_into_id: 3,
        location_source: "manual",
        manual_fields: ["location", "latitude", "longitude"],
        location_accuracy: "exact",
        latitude: 45.25,
        longitude: 19.84,
      },
      { readOnly: true },
    );

    expect(
      screen.getByText(
        "This record was merged and is read-only; its location metadata is kept for reference.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Geocode address" })).not.toBeInTheDocument();
    expect(screen.queryByText("Manually protected location")).not.toBeInTheDocument();
    expect(screen.queryByText("No address is stored for this company")).not.toBeInTheDocument();
    expect(screen.getByText("Manual protected")).toBeInTheDocument();
    expect(screen.getByText("Manual entry")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open on OpenStreetMap" })).toHaveAttribute(
      "href",
      "https://www.openstreetmap.org/?mlat=45.25&mlon=19.84#map=16/45.25/19.84",
    );
    expect(lastMap().sources[MAP_SOURCE_IDS.companies].data.features).toHaveLength(1);
  });

  it("detects manual protection from manual fields or a manual location source", () => {
    const first = renderCard({
      location_source: "geocoder:nominatim",
      manual_fields: ["latitude"],
    });
    expect(screen.getByText("Manual protected")).toBeInTheDocument();
    expect(screen.getByText("Manually protected location")).toBeInTheDocument();
    expect(screen.getByText("Geocoder: Nominatim (OpenStreetMap)")).toBeInTheDocument();
    first.unmount();

    renderCard({ location_source: "manual", manual_fields: [] });
    expect(screen.getByText("Manual protected")).toBeInTheDocument();
    expect(screen.getByText("Manually protected location")).toBeInTheDocument();
    expect(screen.getByText("Manual entry")).toBeInTheDocument();
  });

  it("flags approximate accuracy and unassigned districts", () => {
    renderCard({
      location_accuracy: "approximate",
      location_source: null,
      district_id: null,
      district_name: null,
      geocoding_provider: null,
      geocoded_at: null,
      normalized_address: null,
      manual_fields: [],
    });

    expect(screen.getByText("Approximate")).toBeInTheDocument();
    expect(screen.getByText("Not an exact entrance")).toBeInTheDocument();
    expect(screen.getByText("No district assigned")).toBeInTheDocument();
    expect(screen.getByText("Not geocoded")).toBeInTheDocument();
    expect(screen.getByText("Never")).toBeInTheDocument();
    expect(screen.getByText("Not available")).toBeInTheDocument();
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText("Manual protected")).not.toBeInTheDocument();
  });
});
