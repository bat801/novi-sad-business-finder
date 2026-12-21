import {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from "react";
import { Link } from "react-router-dom";
import {
  Map as MapLibreMap,
  NavigationControl,
  type FilterSpecification,
  type GeoJSONSource,
  type LayerSpecification,
  type MapMouseEvent,
} from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import type { FeatureCollection, Geometry, Point as GeoJSONPoint } from "geojson";
import { AlertTriangle, ExternalLink, Mail, Phone, X } from "lucide-react";
import { getErrorMessage } from "@/lib/api";
import { cn } from "@/lib/cn";
import { categoryLabel, formatScore, verificationLabel } from "@/lib/format";
import {
  CLUSTER_MAX_ZOOM,
  CLUSTER_RADIUS,
  DEFAULT_MAP_COLOR,
  MAP_LAYER_IDS,
  MAP_SOURCE_IDS,
  MAP_STYLE_URL,
  NOVI_SAD_CENTER,
  NOVI_SAD_ZOOM,
  SELECTED_FOCUS_ZOOM,
  isApproximateLocation,
  mapPointsToFeatureCollection,
} from "@/lib/map";
import type {
  CompanyMapPoint,
  DistrictFeatureCollection,
  DistrictGeometry,
  DistrictFeatureProperties,
} from "@/types";
import { Badge } from "@/components/ui/Badge";
import { AccuracyBadge, CategoryBadge, VerificationBadge } from "@/components/StatusBadges";

export interface MapViewHandle {
  /** Fit the viewport to all currently rendered company markers. */
  fitToPoints: () => void;
  /** Centre and zoom on one company marker (when it has coordinates). */
  focusCompany: (companyId: number, options?: { zoom?: number }) => void;
}

export interface MapViewProps {
  points: CompanyMapPoint[];
  districts?: DistrictFeatureCollection | null;
  selectedCompanyId?: number | null;
  selectedDistrictId?: number | null;
  onSelectCompany?: (companyId: number | null) => void;
  initialCenter?: [number, number];
  initialZoom?: number;
  showNavigation?: boolean;
  showAttribution?: boolean;
  showPopup?: boolean;
  className?: string;
}

type AnyGeometry = Geometry | DistrictGeometry;

interface RenderedFeature {
  properties?: Record<string, unknown> | null;
  geometry?: AnyGeometry | null;
  layer?: { id?: string };
}

const EMPTY_DISTRICTS: FeatureCollection<DistrictGeometry, DistrictFeatureProperties> = {
  type: "FeatureCollection",
  features: [],
};

const MARKER_LAYERS: string[] = [MAP_LAYER_IDS.precise, MAP_LAYER_IDS.approximate];
const CLICKABLE_LAYERS: string[] = [MAP_LAYER_IDS.clusters, ...MARKER_LAYERS];

function selectedCompanyFilter(companyId: number | null): FilterSpecification {
  return [
    "all",
    ["!", ["has", "point_count"]],
    ["==", ["get", "company_id"], companyId ?? -1],
  ] as unknown as FilterSpecification;
}

function districtFilter(districtId: number | null): FilterSpecification {
  return ["==", ["get", "id"], districtId ?? -1] as unknown as FilterSpecification;
}

function companyLayerFilter(approximate: boolean): FilterSpecification {
  return [
    "all",
    ["!", ["has", "point_count"]],
    ["==", ["get", "approximate"], approximate],
  ] as unknown as FilterSpecification;
}

function categoryColorExpression(): unknown[] {
  return [
    "match",
    ["get", "category"],
    "it",
    "#0284c7",
    "logistics",
    "#d97706",
    "other",
    "#475569",
    "uncertain",
    "#7c3aed",
    DEFAULT_MAP_COLOR,
  ];
}

function buildLayers(): LayerSpecification[] {
  return [
    {
      id: MAP_LAYER_IDS.districtsFill,
      type: "fill",
      source: MAP_SOURCE_IDS.districts,
      paint: {
        "fill-color": "#64748b",
        "fill-opacity": 0.04,
      },
    },
    {
      id: MAP_LAYER_IDS.districtsLine,
      type: "line",
      source: MAP_SOURCE_IDS.districts,
      paint: {
        "line-color": "#64748b",
        "line-opacity": 0.32,
        "line-width": 1,
      },
    },
    {
      id: MAP_LAYER_IDS.districtsSelectedFill,
      type: "fill",
      source: MAP_SOURCE_IDS.districts,
      filter: districtFilter(null),
      paint: {
        "fill-color": "#2563eb",
        "fill-opacity": 0.1,
      },
    },
    {
      id: MAP_LAYER_IDS.districtsSelectedLine,
      type: "line",
      source: MAP_SOURCE_IDS.districts,
      filter: districtFilter(null),
      paint: {
        "line-color": "#1d4ed8",
        "line-opacity": 0.75,
        "line-width": 2,
      },
    },
    {
      id: MAP_LAYER_IDS.selectedHalo,
      type: "circle",
      source: MAP_SOURCE_IDS.companies,
      filter: selectedCompanyFilter(null),
      paint: {
        "circle-color": "rgba(37, 99, 235, 0.12)",
        "circle-radius": 13,
        "circle-stroke-color": "#1d4ed8",
        "circle-stroke-width": 2.5,
        "circle-stroke-opacity": 0.9,
      },
    },
    {
      id: MAP_LAYER_IDS.clusters,
      type: "circle",
      source: MAP_SOURCE_IDS.companies,
      filter: ["has", "point_count"] as unknown as FilterSpecification,
      paint: {
        "circle-color": [
          "step",
          ["get", "point_count"],
          "#38bdf8",
          10,
          "#0284c7",
          50,
          "#1d4ed8",
        ] as never,
        "circle-radius": ["step", ["get", "point_count"], 16, 10, 20, 50, 26] as never,
        "circle-stroke-color": "#ffffff",
        "circle-stroke-width": 2.5,
        "circle-opacity": 0.92,
      },
    },
    {
      id: MAP_LAYER_IDS.clusterCount,
      type: "symbol",
      source: MAP_SOURCE_IDS.companies,
      filter: ["has", "point_count"] as unknown as FilterSpecification,
      layout: {
        "text-field": ["get", "point_count_abbreviated"],
        "text-font": ["Noto Sans Bold"],
        "text-size": 12,
        "text-allow-overlap": true,
      },
      paint: {
        "text-color": "#ffffff",
      },
    },
    {
      id: MAP_LAYER_IDS.precise,
      type: "circle",
      source: MAP_SOURCE_IDS.companies,
      filter: companyLayerFilter(false),
      paint: {
        "circle-color": categoryColorExpression() as never,
        "circle-radius": 7,
        "circle-opacity": 0.95,
        "circle-stroke-color": "#ffffff",
        "circle-stroke-width": 2,
      },
    },
    {
      id: MAP_LAYER_IDS.approximate,
      type: "circle",
      source: MAP_SOURCE_IDS.companies,
      filter: companyLayerFilter(true),
      paint: {
        "circle-color": "#ffffff",
        "circle-opacity": 0.95,
        "circle-radius": 7,
        "circle-stroke-color": categoryColorExpression() as never,
        "circle-stroke-width": 2.5,
      },
    },
  ] as unknown as LayerSpecification[];
}

function featurePointCoordinates(geometry: AnyGeometry | null | undefined): [number, number] | null {
  if (!geometry || geometry.type !== "Point") {
    return null;
  }
  const [longitude, latitude] = (geometry as GeoJSONPoint).coordinates;
  if (!Number.isFinite(longitude) || !Number.isFinite(latitude)) {
    return null;
  }
  return [longitude, latitude];
}

function fitPoints(map: MapLibreMap, points: CompanyMapPoint[]): void {
  if (points.length === 0) {
    return;
  }
  if (points.length === 1) {
    map.easeTo({
      center: [points[0].longitude, points[0].latitude],
      zoom: 14,
      duration: 450,
    });
    return;
  }
  const longitudes = points.map((point) => point.longitude);
  const latitudes = points.map((point) => point.latitude);
  const bounds: [[number, number], [number, number]] = [
    [Math.min(...longitudes), Math.min(...latitudes)],
    [Math.max(...longitudes), Math.max(...latitudes)],
  ];
  map.fitBounds(bounds, { padding: 56, maxZoom: 14, duration: 450 });
}

function focusMapPoint(map: MapLibreMap, point: CompanyMapPoint, zoom?: number): void {
  const currentZoom = map.getZoom();
  const targetZoom = Math.max(zoom ?? SELECTED_FOCUS_ZOOM, currentZoom < 15 ? 15 : currentZoom);
  map.easeTo({
    center: [point.longitude, point.latitude],
    zoom: targetZoom,
    duration: 500,
  });
}

export const MapView = forwardRef<MapViewHandle, MapViewProps>(function MapView(
  {
    points,
    districts = null,
    selectedCompanyId = null,
    selectedDistrictId = null,
    onSelectCompany,
    initialCenter = NOVI_SAD_CENTER,
    initialZoom = NOVI_SAD_ZOOM,
    showNavigation = true,
    showAttribution = true,
    showPopup = true,
    className,
  },
  ref,
) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const readyRef = useRef(false);
  const pendingFitRef = useRef(false);
  const pendingFocusRef = useRef<number | null>(null);
  const [mapReady, setMapReady] = useState(false);
  const [initError, setInitError] = useState<string | null>(null);
  const [popupPosition, setPopupPosition] = useState<{ x: number; y: number } | null>(null);

  const pointsRef = useRef(points);
  const districtsRef = useRef<FeatureCollection<DistrictGeometry, DistrictFeatureProperties>>(
    districts ?? EMPTY_DISTRICTS,
  );
  const selectedCompanyIdRef = useRef<number | null>(selectedCompanyId);
  const selectedDistrictIdRef = useRef<number | null>(selectedDistrictId);
  const onSelectCompanyRef = useRef(onSelectCompany);

  const pointsGeoJson = useMemo(() => mapPointsToFeatureCollection(points), [points]);
  const districtsGeoJson = useMemo(
    () => districts ?? EMPTY_DISTRICTS,
    [districts],
  );
  const selectedPoint = useMemo(
    () => points.find((point) => point.id === selectedCompanyId) ?? null,
    [points, selectedCompanyId],
  );

  pointsRef.current = points;
  districtsRef.current = districts ?? EMPTY_DISTRICTS;
  selectedCompanyIdRef.current = selectedCompanyId;
  selectedDistrictIdRef.current = selectedDistrictId;
  onSelectCompanyRef.current = onSelectCompany;

  const selectedPointRef = useRef<CompanyMapPoint | null>(selectedPoint);
  selectedPointRef.current = selectedPoint;

  const updatePopupPosition = useCallback(() => {
    const map = mapRef.current;
    const point = selectedPointRef.current;
    if (!map || !point) {
      setPopupPosition(null);
      return;
    }
    try {
      const projected = map.project([point.longitude, point.latitude]);
      setPopupPosition({ x: projected.x, y: projected.y });
    } catch {
      setPopupPosition(null);
    }
  }, []);

  const handleSelect = useCallback((companyId: number | null) => {
    onSelectCompanyRef.current?.(companyId);
  }, []);

  const fitToPoints = useCallback(() => {
    const map = mapRef.current;
    if (!map || !readyRef.current) {
      pendingFitRef.current = true;
      return;
    }
    fitPoints(map, pointsRef.current);
  }, []);

  const focusCompany = useCallback((companyId: number, options?: { zoom?: number }) => {
    const map = mapRef.current;
    if (!map || !readyRef.current) {
      pendingFocusRef.current = companyId;
      return;
    }
    const point = pointsRef.current.find((item) => item.id === companyId);
    if (point) {
      focusMapPoint(map, point, options?.zoom);
    }
  }, []);

  useImperativeHandle(
    ref,
    () => ({
      fitToPoints,
      focusCompany,
    }),
    [fitToPoints, focusCompany],
  );

  // Create the MapLibre map once per mount.
  useEffect(() => {
    const container = containerRef.current;
    if (!container) {
      return undefined;
    }

    let map: MapLibreMap;
    try {
      map = new MapLibreMap({
        container,
        style: MAP_STYLE_URL,
        center: initialCenter,
        zoom: initialZoom,
        attributionControl: false,
      });
    } catch (error) {
      setInitError(getErrorMessage(error));
      return undefined;
    }

    mapRef.current = map;
    if (showNavigation) {
      map.addControl(new NavigationControl({ visualizePitch: false }), "top-right");
    }

    const handlePointerEnter = () => {
      const current = mapRef.current;
      if (current) {
        current.getCanvas().style.cursor = "pointer";
      }
    };
    const handlePointerLeave = () => {
      const current = mapRef.current;
      if (current) {
        current.getCanvas().style.cursor = "";
      }
    };
    const handleMove = () => {
      updatePopupPosition();
    };

    const handleClick = (event: MapMouseEvent) => {
      const current = mapRef.current;
      if (!current) {
        return;
      }
      const features = current.queryRenderedFeatures(event.point, {
        layers: CLICKABLE_LAYERS,
      }) as unknown as RenderedFeature[];
      if (features.length === 0) {
        handleSelect(null);
        return;
      }

      const cluster = features.find(
        (feature) => feature.properties?.point_count !== undefined,
      );
      if (cluster) {
        const clusterId = Number(cluster.properties?.cluster_id);
        const coordinates = featurePointCoordinates(cluster.geometry);
        const source = current.getSource(MAP_SOURCE_IDS.companies) as
          | GeoJSONSource
          | undefined;
        if (source && coordinates && Number.isFinite(clusterId)) {
          void source
            .getClusterExpansionZoom(clusterId)
            .then((zoom) => {
              current.easeTo({
                center: coordinates,
                zoom,
                duration: 450,
              });
            })
            .catch(() => undefined);
        }
        return;
      }

      const marker = features.find(
        (feature) => feature.properties?.company_id !== undefined,
      );
      if (marker) {
        const companyId = Number(marker.properties?.company_id);
        if (Number.isFinite(companyId)) {
          handleSelect(companyId);
        }
        return;
      }
      handleSelect(null);
    };

    const handleLoad = () => {
      if (readyRef.current) {
        return;
      }
      readyRef.current = true;

      map.addSource(MAP_SOURCE_IDS.districts, {
        type: "geojson",
        data: districtsRef.current,
      });
      map.addSource(MAP_SOURCE_IDS.companies, {
        type: "geojson",
        data: mapPointsToFeatureCollection(pointsRef.current),
        cluster: true,
        clusterMaxZoom: CLUSTER_MAX_ZOOM,
        clusterRadius: CLUSTER_RADIUS,
      });
      for (const layer of buildLayers()) {
        map.addLayer(layer);
      }
      map.setFilter(
        MAP_LAYER_IDS.selectedHalo,
        selectedCompanyFilter(selectedCompanyIdRef.current),
      );
      map.setFilter(
        MAP_LAYER_IDS.districtsSelectedFill,
        districtFilter(selectedDistrictIdRef.current),
      );
      map.setFilter(
        MAP_LAYER_IDS.districtsSelectedLine,
        districtFilter(selectedDistrictIdRef.current),
      );

      setMapReady(true);
      updatePopupPosition();

      const pendingFocus = pendingFocusRef.current;
      const shouldFit = pendingFitRef.current;
      pendingFocusRef.current = null;
      pendingFitRef.current = false;
      if (pendingFocus !== null) {
        const point = pointsRef.current.find((item) => item.id === pendingFocus);
        if (point) {
          focusMapPoint(map, point);
        }
      } else if (shouldFit) {
        fitPoints(map, pointsRef.current);
      }
    };

    map.on("click", handleClick);
    for (const layerId of [...CLICKABLE_LAYERS]) {
      map.on("mouseenter", layerId, handlePointerEnter);
      map.on("mouseleave", layerId, handlePointerLeave);
    }
    map.on("move", handleMove);
    map.on("zoom", handleMove);
    map.on("resize", handleMove);
    map.on("load", handleLoad);

    return () => {
      readyRef.current = false;
      if (mapRef.current === map) {
        mapRef.current = null;
      }
      try {
        map.remove();
      } catch {
        // Ignore teardown failures from partially initialized maps.
      }
    };
    // The map instance is created once per mount; latest props are read via refs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Keep source data and selection overlays in sync with props.
  useEffect(() => {
    if (!mapReady) {
      return;
    }
    const map = mapRef.current;
    if (!map) {
      return;
    }
    const source = map.getSource(MAP_SOURCE_IDS.companies) as GeoJSONSource | undefined;
    source?.setData(pointsGeoJson);
  }, [mapReady, pointsGeoJson]);

  useEffect(() => {
    if (!mapReady) {
      return;
    }
    const map = mapRef.current;
    if (!map) {
      return;
    }
    const source = map.getSource(MAP_SOURCE_IDS.districts) as GeoJSONSource | undefined;
    source?.setData(districtsGeoJson);
  }, [mapReady, districtsGeoJson]);

  useEffect(() => {
    if (!mapReady) {
      return;
    }
    const map = mapRef.current;
    if (!map) {
      return;
    }
    map.setFilter(MAP_LAYER_IDS.selectedHalo, selectedCompanyFilter(selectedCompanyId));
  }, [mapReady, selectedCompanyId]);

  useEffect(() => {
    if (!mapReady) {
      return;
    }
    const map = mapRef.current;
    if (!map) {
      return;
    }
    const filter = districtFilter(selectedDistrictId);
    map.setFilter(MAP_LAYER_IDS.districtsSelectedFill, filter);
    map.setFilter(MAP_LAYER_IDS.districtsSelectedLine, filter);
  }, [mapReady, selectedDistrictId]);

  useEffect(() => {
    if (!mapReady) {
      setPopupPosition(null);
      return;
    }
    updatePopupPosition();
  }, [mapReady, selectedPoint, updatePopupPosition]);

  return (
    <div className={cn("relative overflow-hidden bg-slate-100", className)}>
      <div ref={containerRef} className="absolute inset-0" />

      {initError && (
        <div
          className="absolute inset-0 z-20 flex items-center justify-center bg-card/90 p-4 text-center"
          role="alert"
        >
          <div className="max-w-sm space-y-2 text-sm text-muted-foreground">
            <AlertTriangle className="mx-auto h-5 w-5 text-amber-600" aria-hidden="true" />
            <p className="font-medium text-foreground">Interactive map unavailable</p>
            <p>{initError}</p>
          </div>
        </div>
      )}

      {showPopup && selectedPoint && popupPosition && !initError && (
        <div
          className="absolute z-10 w-64 rounded-lg border border-border bg-card p-3 text-left shadow-lg"
          style={{
            left: popupPosition.x,
            top: popupPosition.y,
            transform: "translate(-50%, calc(-100% - 16px))",
          }}
          role="dialog"
          aria-label={`Map popup for ${selectedPoint.name}`}
        >
          <div className="flex items-start justify-between gap-2">
            <Link
              to={`/companies/${selectedPoint.id}`}
              className="text-sm font-semibold leading-5 text-foreground hover:text-primary hover:underline"
            >
              {selectedPoint.name}
            </Link>
            {onSelectCompany && (
              <button
                type="button"
                onClick={() => handleSelect(null)}
                aria-label="Close company popup"
                className="-mr-1 -mt-1 rounded p-1 text-muted-foreground transition hover:bg-muted hover:text-foreground"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
            <CategoryBadge
              category={selectedPoint.category}
              label={selectedPoint.category_label || categoryLabel(selectedPoint.category)}
            />
            <VerificationBadge
              status={selectedPoint.verification_status}
              className="[&]:text-[10px]"
            />
            {selectedPoint.needs_review && <Badge tone="amber">Needs review</Badge>}
          </div>

          <p className="mt-2 text-xs leading-5 text-muted-foreground">
            {selectedPoint.address ?? "No address recorded"}
            {selectedPoint.district_name ? ` · ${selectedPoint.district_name}` : ""}
          </p>

          <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
            <AccuracyBadge accuracy={selectedPoint.location_accuracy} />
            {isApproximateLocation(selectedPoint.location_accuracy) && (
              <span className="text-[11px] leading-4 text-amber-700">
                Approximate position — not an exact entrance
              </span>
            )}
          </div>

          {(selectedPoint.primary_email || selectedPoint.primary_phone) && (
            <div className="mt-2 space-y-1 border-t border-border pt-2 text-xs">
              {selectedPoint.primary_email && (
                <p className="flex items-center gap-1.5 text-foreground">
                  <Mail className="h-3 w-3 shrink-0 text-muted-foreground" aria-hidden="true" />
                  <span className="truncate">{selectedPoint.primary_email}</span>
                </p>
              )}
              {selectedPoint.primary_phone && (
                <p className="flex items-center gap-1.5 text-foreground">
                  <Phone className="h-3 w-3 shrink-0 text-muted-foreground" aria-hidden="true" />
                  {selectedPoint.primary_phone}
                </p>
              )}
            </div>
          )}

          <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-border pt-2">
            <span className="text-[11px] text-muted-foreground">
              Quality {formatScore(selectedPoint.data_quality_score)}
              {selectedPoint.verification_status
                ? ` · ${verificationLabel(selectedPoint.verification_status)}`
                : ""}
            </span>
            <Link
              to={`/companies/${selectedPoint.id}`}
              className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
            >
              Open company profile
              <ExternalLink className="h-3 w-3" aria-hidden="true" />
            </Link>
          </div>
        </div>
      )}

      {showAttribution && (
        <div className="pointer-events-auto absolute bottom-0 right-0 z-10 max-w-full truncate rounded-tl bg-card/90 px-2 py-0.5 text-[10px] leading-4 text-muted-foreground shadow-sm">
          <a
            href="https://openfreemap.org"
            target="_blank"
            rel="noreferrer noopener"
            className="hover:text-foreground hover:underline"
          >
            OpenFreeMap
          </a>
          {" · "}
          <a
            href="https://www.openstreetmap.org/copyright"
            target="_blank"
            rel="noreferrer noopener"
            className="hover:text-foreground hover:underline"
          >
            © OpenStreetMap contributors
          </a>
        </div>
      )}
    </div>
  );
});
