import { createRef, useState, type ReactElement } from "react";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("maplibre-gl", () => import("@/test/maplibreMock"));

import { MapView, type MapViewHandle } from "@/components/MapView";
import { MAP_LAYER_IDS, MAP_SOURCE_IDS } from "@/lib/map";
import { MockMap, lastMap, resetMapMock } from "@/test/maplibreMock";
import type { CompanyMapPoint, DistrictFeatureCollection } from "@/types";

const points: CompanyMapPoint[] = [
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
    location_accuracy: "approximate",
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

const districts: DistrictFeatureCollection = {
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
        company_count: 1,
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
        company_count: 1,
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

function renderMap(ui: ReactElement) {
  return render(<MemoryRouter>{ui}</MemoryRouter>);
}

function ControlledMap({ onSelect }: { onSelect?: (companyId: number | null) => void }) {
  const [selected, setSelected] = useState<number | null>(null);
  return (
    <MapView
      points={points}
      districts={districts}
      selectedCompanyId={selected}
      onSelectCompany={(companyId) => {
        setSelected(companyId);
        onSelect?.(companyId);
      }}
    />
  );
}

beforeEach(() => {
  resetMapMock();
});

describe("MapView", () => {
  it("adds district and clustered company sources, layered styles and attribution", () => {
    renderMap(
      <MapView
        points={points}
        districts={districts}
        selectedDistrictId={1}
        selectedCompanyId={null}
      />,
    );

    const map = lastMap();
    expect(map.options.style).toBe("https://tiles.openfreemap.org/styles/liberty");
    expect(map.options.center).toEqual([19.8335, 45.2671]);
    expect(map.options.zoom).toBe(12);
    expect(map.options.attributionControl).toBe(false);

    expect(map.sources[MAP_SOURCE_IDS.districts]?.data).toBe(districts);
    const companies = map.sources[MAP_SOURCE_IDS.companies];
    expect(companies.spec).toMatchObject({
      type: "geojson",
      cluster: true,
      clusterMaxZoom: 14,
      clusterRadius: 50,
    });
    expect(companies.data.features).toHaveLength(2);
    expect(companies.data.features[0].geometry).toEqual({
      type: "Point",
      coordinates: [19.8452, 45.2551],
    });
    expect(companies.data.features[0].properties).toMatchObject({
      company_id: 1,
      name: "Alfa Softver DOO",
      category: "it",
      approximate: false,
      primary_email: "office@alfasoft.rs",
      needs_review: false,
    });
    expect(companies.data.features[1].properties).toMatchObject({
      company_id: 2,
      approximate: true,
      category: "logistics",
    });

    expect(map.layers.map((layer) => layer.id)).toEqual([
      MAP_LAYER_IDS.districtsFill,
      MAP_LAYER_IDS.districtsLine,
      MAP_LAYER_IDS.districtsSelectedFill,
      MAP_LAYER_IDS.districtsSelectedLine,
      MAP_LAYER_IDS.selectedHalo,
      MAP_LAYER_IDS.clusters,
      MAP_LAYER_IDS.clusterCount,
      MAP_LAYER_IDS.precise,
      MAP_LAYER_IDS.approximate,
    ]);

    expect(map.getLayer(MAP_LAYER_IDS.precise)?.filter).toEqual([
      "all",
      ["!", ["has", "point_count"]],
      ["==", ["get", "approximate"], false],
    ]);
    expect(map.getLayer(MAP_LAYER_IDS.approximate)?.filter).toEqual([
      "all",
      ["!", ["has", "point_count"]],
      ["==", ["get", "approximate"], true],
    ]);
    expect(map.getLayer(MAP_LAYER_IDS.districtsSelectedFill)?.filter).toEqual([
      "==",
      ["get", "id"],
      1,
    ]);
    expect(map.getLayer(MAP_LAYER_IDS.districtsSelectedLine)?.filter).toEqual([
      "==",
      ["get", "id"],
      1,
    ]);
    expect(map.getLayer(MAP_LAYER_IDS.clusterCount)?.layout).toMatchObject({
      "text-font": ["Noto Sans Bold"],
    });

    expect(map.controls).toHaveLength(1);
    expect(map.controls[0]?.position).toBe("top-right");

    expect(screen.getByRole("link", { name: "OpenFreeMap" })).toHaveAttribute(
      "href",
      "https://openfreemap.org",
    );
    expect(screen.getByRole("link", { name: "© OpenStreetMap contributors" })).toHaveAttribute(
      "href",
      "https://www.openstreetmap.org/copyright",
    );

    act(() => {
      map.emitLayer("mouseenter", MAP_LAYER_IDS.precise);
    });
    expect(map.canvas.style.cursor).toBe("pointer");
    act(() => {
      map.emitLayer("mouseleave", MAP_LAYER_IDS.precise);
    });
    expect(map.canvas.style.cursor).toBe("");
  });

  it("selects a company from a marker click, shows a popup and clears on background click", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    renderMap(<ControlledMap onSelect={onSelect} />);
    const map = lastMap();

    map.queryRenderedFeatures.mockReturnValueOnce([
      {
        properties: { company_id: 1 },
        geometry: { type: "Point", coordinates: [19.8452, 45.2551] },
      },
    ]);
    act(() => {
      map.emit("click", { point: { x: 100, y: 80 } });
    });

    expect(onSelect).toHaveBeenLastCalledWith(1);
    expect(map.queryRenderedFeatures).toHaveBeenCalledWith(
      { x: 100, y: 80 },
      {
        layers: [
          MAP_LAYER_IDS.clusters,
          MAP_LAYER_IDS.precise,
          MAP_LAYER_IDS.approximate,
        ],
      },
    );

    const dialog = await screen.findByRole("dialog", {
      name: "Map popup for Alfa Softver DOO",
    });
    expect(map.project).toHaveBeenCalledWith([19.8452, 45.2551]);
    expect(within(dialog).getByText("IT")).toBeInTheDocument();
    expect(within(dialog).getByText("Source confirmed")).toBeInTheDocument();
    expect(within(dialog).getByText(/Bulevar Oslobođenja 12/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Centar/)).toBeInTheDocument();
    expect(within(dialog).getByText("Building-level")).toBeInTheDocument();
    expect(within(dialog).getByText("office@alfasoft.rs")).toBeInTheDocument();
    expect(within(dialog).getByText("+381641000001")).toBeInTheDocument();
    expect(within(dialog).getByText(/Quality 73/)).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "Alfa Softver DOO" })).toHaveAttribute(
      "href",
      "/companies/1",
    );
    expect(within(dialog).getByRole("link", { name: /Open company profile/ })).toHaveAttribute(
      "href",
      "/companies/1",
    );
    expect(
      within(dialog).queryByText("Approximate position — not an exact entrance"),
    ).not.toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Close company popup" }));
    expect(onSelect).toHaveBeenLastCalledWith(null);
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    map.queryRenderedFeatures.mockReturnValueOnce([]);
    act(() => {
      map.emit("click", { point: { x: 5, y: 5 } });
    });
    expect(onSelect).toHaveBeenLastCalledWith(null);
  });

  it("flags approximate positions and missing contacts in the popup", async () => {
    renderMap(
      <MapView
        points={[points[1]]}
        selectedCompanyId={2}
        onSelectCompany={vi.fn()}
      />,
    );

    const dialog = await screen.findByRole("dialog", {
      name: "Map popup for Dunav Trans",
    });
    expect(within(dialog).getByText("Transportation & Logistics")).toBeInTheDocument();
    expect(within(dialog).getByText("Unverified")).toBeInTheDocument();
    expect(within(dialog).getByText("Needs review")).toBeInTheDocument();
    expect(within(dialog).getByText(/No address recorded/)).toBeInTheDocument();
    expect(within(dialog).getByText("Approximate")).toBeInTheDocument();
    expect(
      within(dialog).getByText("Approximate position — not an exact entrance"),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/Quality 45/)).toBeInTheDocument();
  });

  it("zooms into clusters using the source expansion zoom", async () => {
    MockMap.clusterExpansionZoom = 16;
    renderMap(<MapView points={points} />);
    const map = lastMap();
    const companies = map.sources[MAP_SOURCE_IDS.companies];

    map.queryRenderedFeatures.mockReturnValueOnce([
      {
        properties: { point_count: 2, cluster_id: 42 },
        geometry: { type: "Point", coordinates: [19.84, 45.26] },
      },
    ]);
    act(() => {
      map.emit("click", { point: { x: 50, y: 60 } });
    });

    expect(companies.getClusterExpansionZoom).toHaveBeenCalledWith(42);
    await waitFor(() => {
      expect(map.easeTo).toHaveBeenCalledWith({
        center: [19.84, 45.26],
        zoom: 16,
        duration: 450,
      });
    });
  });

  it("fits to all points and focuses one company through the imperative handle", () => {
    const ref = createRef<MapViewHandle>();
    renderMap(<MapView ref={ref} points={points} />);
    const map = lastMap();

    act(() => {
      ref.current?.fitToPoints();
    });
    expect(map.fitBounds).toHaveBeenCalledWith(
      [
        [19.8335, 45.2551],
        [19.8452, 45.2671],
      ],
      { padding: 56, maxZoom: 14, duration: 450 },
    );

    act(() => {
      ref.current?.focusCompany(2);
    });
    expect(map.easeTo).toHaveBeenLastCalledWith({
      center: [19.8335, 45.2671],
      zoom: 15,
      duration: 500,
    });

    // Existing higher zoom is preserved when focusing.
    map.zoom = 17;
    act(() => {
      ref.current?.focusCompany(1);
    });
    expect(map.easeTo).toHaveBeenLastCalledWith({
      center: [19.8452, 45.2551],
      zoom: 17,
      duration: 500,
    });

    // Unknown company ids are ignored.
    map.easeTo.mockClear();
    act(() => {
      ref.current?.focusCompany(999);
    });
    expect(map.easeTo).not.toHaveBeenCalled();

    const singleRef = createRef<MapViewHandle>();
    renderMap(<MapView ref={singleRef} points={[points[0]]} />);
    const singleMap = lastMap();
    act(() => {
      singleRef.current?.fitToPoints();
    });
    expect(singleMap.easeTo).toHaveBeenCalledWith({
      center: [19.8452, 45.2551],
      zoom: 14,
      duration: 450,
    });
  });

  it("queues fit and focus calls until the map has loaded", () => {
    MockMap.autoLoad = false;
    const fitRef = createRef<MapViewHandle>();
    renderMap(<MapView ref={fitRef} points={points} />);
    const fitMap = lastMap();
    expect(fitMap.layers).toHaveLength(0);

    act(() => {
      fitRef.current?.fitToPoints();
    });
    expect(fitMap.fitBounds).not.toHaveBeenCalled();

    act(() => {
      fitMap.emit("load");
    });
    expect(fitMap.layers.length).toBeGreaterThan(0);
    expect(fitMap.fitBounds).toHaveBeenCalledTimes(1);

    const focusRef = createRef<MapViewHandle>();
    renderMap(<MapView ref={focusRef} points={points} />);
    const focusMap = lastMap();
    act(() => {
      focusRef.current?.focusCompany(2);
    });
    expect(focusMap.easeTo).not.toHaveBeenCalled();

    act(() => {
      focusMap.emit("load");
    });
    expect(focusMap.fitBounds).not.toHaveBeenCalled();
    expect(focusMap.easeTo).toHaveBeenCalledWith({
      center: [19.8335, 45.2671],
      zoom: 15,
      duration: 500,
    });
  });

  it("updates source data, selection filters and popup when props change", async () => {
    const { rerender } = renderMap(
      <MapView
        points={[points[0]]}
        districts={districts}
        selectedCompanyId={null}
        selectedDistrictId={null}
      />,
    );
    const map = lastMap();
    const companies = map.sources[MAP_SOURCE_IDS.companies];
    expect(map.getFilter(MAP_LAYER_IDS.selectedHalo)).toEqual([
      "all",
      ["!", ["has", "point_count"]],
      ["==", ["get", "company_id"], -1],
    ]);
    expect(map.getLayer(MAP_LAYER_IDS.districtsSelectedFill)?.filter).toEqual([
      "==",
      ["get", "id"],
      -1,
    ]);

    rerender(
      <MemoryRouter>
        <MapView
          points={points}
          districts={districts}
          selectedCompanyId={2}
          selectedDistrictId={2}
        />
      </MemoryRouter>,
    );

    expect(companies.setData).toHaveBeenCalled();
    const lastData = companies.setData.mock.calls.at(-1)?.[0];
    expect(lastData?.features).toHaveLength(2);
    expect(map.getFilter(MAP_LAYER_IDS.selectedHalo)).toEqual([
      "all",
      ["!", ["has", "point_count"]],
      ["==", ["get", "company_id"], 2],
    ]);
    expect(map.getLayer(MAP_LAYER_IDS.districtsSelectedFill)?.filter).toEqual([
      "==",
      ["get", "id"],
      2,
    ]);
    expect(map.getLayer(MAP_LAYER_IDS.districtsSelectedLine)?.filter).toEqual([
      "==",
      ["get", "id"],
      2,
    ]);
    expect(
      await screen.findByRole("dialog", { name: "Map popup for Dunav Trans" }),
    ).toBeInTheDocument();
  });
});
