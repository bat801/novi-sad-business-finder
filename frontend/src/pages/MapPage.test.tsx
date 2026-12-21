import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";

vi.mock("maplibre-gl", () => import("@/test/maplibreMock"));

import { MapPage } from "@/pages/MapPage";
import { MAP_LAYER_IDS, MAP_SOURCE_IDS } from "@/lib/map";
import { lastMap, resetMapMock } from "@/test/maplibreMock";
import type {
  CompanyMapPoint,
  DistrictFeatureCollection,
} from "@/types";

const samplePoints: CompanyMapPoint[] = [
  {
    id: 1,
    name: "Alfa Softver DOO",
    category: "it",
    category_label: "IT",
    latitude: 45.2551,
    longitude: 19.8452,
    location_accuracy: "building",
    district_id: 1,
    district_name: "Centar",
    address: "Bulevar Oslobođenja 12",
    website: "https://alfasoft.rs",
    verification_status: "source_confirmed",
    data_quality_score: 72.5,
    has_email: true,
    has_phone: true,
    primary_email: "office@alfasoft.rs",
    primary_phone: "+381641000001",
    needs_review: false,
  },
  {
    id: 2,
    name: "Dunav Trans",
    category: "logistics",
    category_label: "Transportation & Logistics",
    latitude: 45.2671,
    longitude: 19.8335,
    location_accuracy: "street",
    district_id: 2,
    district_name: "Grbavica",
    address: null,
    website: null,
    verification_status: "unverified",
    data_quality_score: 45,
    has_email: false,
    has_phone: false,
    primary_email: null,
    primary_phone: null,
    needs_review: true,
  },
];

const districtFeatures: DistrictFeatureCollection = {
  type: "FeatureCollection",
  features: [
    {
      type: "Feature",
      id: 1,
      properties: {
        id: 1,
        name: "Centar",
        city: "Novi Sad",
        boundary_source: "osm",
        company_count: 5,
      },
      geometry: {
        type: "Polygon",
        coordinates: [
          [
            [19.83, 45.25],
            [19.86, 45.25],
            [19.86, 45.27],
            [19.83, 45.27],
            [19.83, 45.25],
          ],
        ],
      },
    },
    {
      type: "Feature",
      id: 2,
      properties: {
        id: 2,
        name: "Grbavica",
        city: "Novi Sad",
        boundary_source: "osm",
        company_count: 2,
      },
      geometry: {
        type: "Polygon",
        coordinates: [
          [
            [19.82, 45.26],
            [19.85, 45.26],
            [19.85, 45.28],
            [19.82, 45.28],
            [19.82, 45.26],
          ],
        ],
      },
    },
  ],
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function LocationProbe() {
  const location = useLocation();
  return <output data-testid="location">{`${location.pathname}${location.search}`}</output>;
}

let fetchMock: Mock;
let mapItems: CompanyMapPoint[];
let mapTotal: number;
let mapTruncated: boolean;
let mapError: { status: number; body: unknown } | null;
let failDistricts: boolean;

function currentLocation(): string {
  return screen.getByTestId("location").textContent ?? "";
}

function mapRequestUrls(): string[] {
  return fetchMock.mock.calls
    .map((call) => String(call[0]))
    .filter((url) => url.includes("/api/companies/map"));
}

function districtRequestUrls(): string[] {
  return fetchMock.mock.calls
    .map((call) => String(call[0]))
    .filter((url) => url.includes("/api/districts/geojson"));
}

function renderPage(initialEntry = "/map") {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route
            path="/map"
            element={
              <>
                <MapPage />
                <LocationProbe />
              </>
            }
          />
          <Route path="/companies" element={<div>Companies directory route</div>} />
          <Route path="/companies/:companyId" element={<div>Company detail route</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  resetMapMock();
  mapItems = samplePoints;
  mapTotal = samplePoints.length;
  mapTruncated = false;
  mapError = null;
  failDistricts = false;

  fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes("/api/districts/geojson")) {
      if (failDistricts) {
        return jsonResponse(
          {
            error: {
              code: "districts_unavailable",
              message: "District boundary API unavailable",
            },
          },
          503,
        );
      }
      return jsonResponse(districtFeatures);
    }
    if (url.includes("/api/companies/map")) {
      if (mapError) {
        return jsonResponse(mapError.body, mapError.status);
      }
      return jsonResponse({
        items: mapItems,
        total: mapTotal,
        truncated: mapTruncated,
      });
    }
    return jsonResponse({ error: { code: "not_found", message: "Not found" } }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("MapPage", () => {
  it("restores filters and a selected company from the URL, loads boundaries and syncs the map", async () => {
    renderPage(
      "/map?category=it&district_id=1&has_email=true&verification_status=source_confirmed&company=1",
    );

    const focusButton = await screen.findByRole("button", {
      name: "Focus Alfa Softver DOO on map",
    });
    expect(focusButton).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("Category")).toHaveValue("it");
    expect(screen.getByLabelText("District")).toHaveValue("1");
    expect(screen.getByLabelText("Has email")).toHaveValue("true");
    expect(screen.getByLabelText("Verification")).toHaveValue("source_confirmed");
    expect(screen.getByText("2 mapped companies")).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByLabelText("District")).toHaveTextContent("Centar (5)");
    });
    expect(screen.getByLabelText("District")).toHaveTextContent("Grbavica (2)");

    expect(
      screen.getByRole("link", { name: "Open directory" }),
    ).toHaveAttribute(
      "href",
      "/companies?category=it&district_id=1&has_email=true&verification_status=source_confirmed",
    );

    const urls = mapRequestUrls();
    expect(urls).toHaveLength(1);
    expect(urls[0]).toBe(
      "/api/companies/map?category=it&district_id=1&has_email=true&verification_status=source_confirmed",
    );
    expect(urls[0]).not.toContain("company=");

    const map = lastMap();
    expect(map.sources[MAP_SOURCE_IDS.companies].data.features).toHaveLength(2);
    await waitFor(() => {
      expect(map.sources[MAP_SOURCE_IDS.districts].data.features).toHaveLength(2);
    });
    expect(map.getLayer(MAP_LAYER_IDS.districtsSelectedFill)?.filter).toEqual([
      "==",
      ["get", "id"],
      1,
    ]);

    expect(
      await screen.findByRole("dialog", { name: "Map popup for Alfa Softver DOO" }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(map.fitBounds).toHaveBeenCalled();
      expect(map.easeTo).toHaveBeenCalledWith({
        center: [19.8452, 45.2551],
        zoom: 15,
        duration: 500,
      });
    });
    expect(currentLocation()).toBe(
      "/map?category=it&district_id=1&has_email=true&verification_status=source_confirmed&company=1",
    );
  });

  it("updates the URL and map query as filters change and resets them", async () => {
    const user = userEvent.setup();
    renderPage("/map");
    await screen.findByRole("button", { name: "Focus Alfa Softver DOO on map" });
    const map = lastMap();

    await user.selectOptions(screen.getByLabelText("Category"), "logistics");
    await waitFor(() => {
      expect(currentLocation()).toBe("/map?category=logistics");
    });
    await waitFor(() => {
      expect(mapRequestUrls()).toContain("/api/companies/map?category=logistics");
    });

    await user.selectOptions(screen.getByLabelText("District"), "1");
    await user.selectOptions(screen.getByLabelText("Has email"), "true");
    await user.selectOptions(screen.getByLabelText("Has website"), "false");
    await user.selectOptions(screen.getByLabelText("Verification"), "source_confirmed");
    await user.selectOptions(screen.getByLabelText("Needs review"), "true");

    const filtersQuery =
      "category=logistics&district_id=1&has_email=true&has_website=false&verification_status=source_confirmed&needs_review=true";
    await waitFor(() => {
      expect(currentLocation()).toBe(`/map?${filtersQuery}`);
    });
    await waitFor(() => {
      expect(mapRequestUrls().at(-1)).toBe(`/api/companies/map?${filtersQuery}`);
    });
    expect(screen.getByText("6 active filters")).toBeInTheDocument();
    await waitFor(() => {
      expect(map.sources[MAP_SOURCE_IDS.companies].setData).toHaveBeenCalled();
    });

    await user.type(screen.getByLabelText("Search"), "alfa");
    await waitFor(
      () => {
        expect(currentLocation()).toBe(`/map?q=alfa&${filtersQuery}`);
      },
      { timeout: 2500 },
    );
    await waitFor(() => {
      expect(mapRequestUrls().at(-1)).toBe(`/api/companies/map?q=alfa&${filtersQuery}`);
    });
    expect(screen.getByText("7 active filters")).toBeInTheDocument();
    expect(map.fitBounds.mock.calls.length).toBeGreaterThan(1);

    await user.click(screen.getByRole("button", { name: "Reset filters" }));
    await waitFor(() => {
      expect(currentLocation()).toBe("/map");
    });
    expect(screen.getByLabelText("Category")).toHaveValue("");
    expect(screen.getByLabelText("District")).toHaveValue("");
    expect(screen.getByLabelText("Search")).toHaveValue("");
    await waitFor(() => {
      expect(mapRequestUrls().at(-1)).toBe("/api/companies/map");
    });
  });

  it("syncs list selection, marker clicks, popup close and clear selection with the URL", async () => {
    const user = userEvent.setup();
    renderPage("/map");
    const row = await screen.findByRole("button", { name: "Focus Alfa Softver DOO on map" });
    const map = lastMap();

    await user.click(row);
    await waitFor(() => {
      expect(currentLocation()).toBe("/map?company=1");
    });
    expect(row).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => {
      expect(map.easeTo).toHaveBeenCalledWith({
        center: [19.8452, 45.2551],
        zoom: 15,
        duration: 500,
      });
    });
    expect(
      await screen.findByRole("dialog", { name: "Map popup for Alfa Softver DOO" }),
    ).toBeInTheDocument();

    map.easeTo.mockClear();
    await user.click(row);
    await waitFor(() => {
      expect(map.easeTo).toHaveBeenCalledWith({
        center: [19.8452, 45.2551],
        zoom: 15,
        duration: 500,
      });
    });
    expect(currentLocation()).toBe("/map?company=1");

    map.queryRenderedFeatures.mockReturnValueOnce([
      {
        properties: { company_id: 2 },
        geometry: { type: "Point", coordinates: [19.8335, 45.2671] },
      },
    ]);
    act(() => {
      map.emit("click", { point: { x: 30, y: 40 } });
    });
    await waitFor(() => {
      expect(currentLocation()).toBe("/map?company=2");
    });
    expect(screen.getByRole("button", { name: "Focus Alfa Softver DOO on map" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(screen.getByRole("button", { name: "Focus Dunav Trans on map" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(
      await screen.findByRole("dialog", { name: "Map popup for Dunav Trans" }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(map.easeTo).toHaveBeenLastCalledWith({
        center: [19.8335, 45.2671],
        zoom: 15,
        duration: 500,
      });
    });

    await user.click(screen.getByRole("button", { name: "Close company popup" }));
    await waitFor(() => {
      expect(currentLocation()).toBe("/map");
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: "Focus Dunav Trans on map" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );

    await user.click(screen.getByRole("button", { name: "Focus Alfa Softver DOO on map" }));
    await waitFor(() => {
      expect(currentLocation()).toBe("/map?company=1");
    });
    await screen.findByRole("dialog", { name: "Map popup for Alfa Softver DOO" });
    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    await waitFor(() => {
      expect(currentLocation()).toBe("/map");
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  it("clears an invalid URL company selection while keeping filters", async () => {
    renderPage("/map?category=it&company=999");
    await screen.findByRole("button", { name: "Focus Alfa Softver DOO on map" });
    await waitFor(() => {
      expect(currentLocation()).toBe("/map?category=it");
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("clears a selected company when changed filters remove it from the results", async () => {
    fetchMock.mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/districts/geojson")) {
        return jsonResponse(districtFeatures);
      }
      if (url.includes("/api/companies/map")) {
        const items = url.includes("category=it") ? [samplePoints[0]] : samplePoints;
        return jsonResponse({ items, total: items.length, truncated: false });
      }
      return jsonResponse({}, 404);
    });

    const user = userEvent.setup();
    renderPage("/map?company=2");
    await screen.findByRole("dialog", { name: "Map popup for Dunav Trans" });

    await user.selectOptions(screen.getByLabelText("Category"), "it");
    await waitFor(() => {
      expect(currentLocation()).toBe("/map?category=it");
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: "Focus Alfa Softver DOO on map" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    const map = lastMap();
    await waitFor(() => {
      const features = map.sources[MAP_SOURCE_IDS.companies].data.features;
      expect(features).toHaveLength(1);
      expect(features[0].properties.company_id).toBe(1);
    });
  });

  it("shows mapped totals and a truncation notice", async () => {
    mapItems = [samplePoints[0]];
    mapTotal = 3;
    mapTruncated = true;
    renderPage("/map");
    await screen.findByRole("button", { name: "Focus Alfa Softver DOO on map" });
    expect(screen.getByText("3 mapped companies")).toBeInTheDocument();
    expect(screen.getByText("Map results truncated")).toBeInTheDocument();
    expect(
      screen.getByText(/Showing the first 1 of 3 mapped companies returned by the map API/),
    ).toBeInTheDocument();
  });

  it("shows empty states with a reset action when filters exclude every mapped company", async () => {
    mapItems = [];
    mapTotal = 0;
    const user = userEvent.setup();
    renderPage("/map?category=it");

    expect(
      await screen.findByText("No mapped companies match these filters"),
    ).toBeInTheDocument();
    expect(screen.getByText("0 mapped companies")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Focus Alfa Softver DOO on map" }),
    ).not.toBeInTheDocument();

    const resetButtons = screen.getAllByRole("button", { name: "Reset filters" });
    expect(resetButtons.length).toBeGreaterThanOrEqual(2);
    await user.click(resetButtons[resetButtons.length - 1]);
    await waitFor(() => {
      expect(currentLocation()).toBe("/map");
    });
    expect(await screen.findByText("No mapped companies yet")).toBeInTheDocument();
    const directoryLinks = screen.getAllByRole("link", { name: "Open directory" });
    expect(directoryLinks.length).toBeGreaterThanOrEqual(2);
    for (const link of directoryLinks) {
      expect(link).toHaveAttribute("href", "/companies");
    }
  });

  it("shows map load errors with retry", async () => {
    mapError = {
      status: 503,
      body: {
        error: {
          code: "map_unavailable",
          message: "Map points are temporarily unavailable",
        },
      },
    };
    const user = userEvent.setup();
    renderPage("/map");

    expect(
      await screen.findByText("Map points are temporarily unavailable"),
    ).toBeInTheDocument();
    expect(screen.getByText("Something went wrong")).toBeInTheDocument();

    mapError = null;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("button", { name: "Focus Alfa Softver DOO on map" }),
    ).toBeInTheDocument();
    expect(mapRequestUrls().length).toBeGreaterThanOrEqual(2);
  });

  it("keeps markers working and shows a retryable warning when district boundaries fail", async () => {
    failDistricts = true;
    const user = userEvent.setup();
    renderPage("/map");

    expect(await screen.findByText("District boundaries unavailable")).toBeInTheDocument();
    expect(screen.getByText(/District boundary API unavailable/)).toBeInTheDocument();
    expect(
      await screen.findByRole("button", { name: "Focus Alfa Softver DOO on map" }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("District")).toHaveTextContent("All districts");
    expect(screen.getByLabelText("District")).not.toHaveTextContent("Centar");
    expect(districtRequestUrls()).toHaveLength(1);

    failDistricts = false;
    await user.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => {
      expect(screen.getByLabelText("District")).toHaveTextContent("Centar (5)");
    });
    expect(screen.queryByText("District boundaries unavailable")).not.toBeInTheDocument();
    expect(districtRequestUrls()).toHaveLength(2);
  });
});
