import type { Feature, FeatureCollection, Point } from "geojson";
import type { Category, CompanyMapPoint, LocationAccuracy } from "@/types";

/** MapLibre style URL. Defaults to the free keyless OpenFreeMap Liberty style. */
const envStyleUrl = import.meta.env.VITE_MAP_STYLE_URL as string | undefined;
export const MAP_STYLE_URL =
  typeof envStyleUrl === "string" && envStyleUrl.trim()
    ? envStyleUrl.trim()
    : "https://tiles.openfreemap.org/styles/liberty";

/** Novi Sad city centre as [longitude, latitude]. */
export const NOVI_SAD_CENTER: [number, number] = [19.8335, 45.2671];
export const NOVI_SAD_ZOOM = 12;

export const SELECTED_FOCUS_ZOOM = 15;
export const CLUSTER_MAX_ZOOM = 14;
export const CLUSTER_RADIUS = 50;

export const MAP_SOURCE_IDS = {
  companies: "companies",
  districts: "districts",
} as const;

export const MAP_LAYER_IDS = {
  districtsFill: "districts-fill",
  districtsLine: "districts-line",
  districtsSelectedFill: "districts-selected-fill",
  districtsSelectedLine: "districts-selected-line",
  selectedHalo: "companies-selected-halo",
  clusters: "companies-clusters",
  clusterCount: "companies-cluster-count",
  precise: "companies-precise",
  approximate: "companies-approximate",
} as const;

export const CATEGORY_MAP_COLORS: Record<Category, string> = {
  it: "#0284c7",
  logistics: "#d97706",
  other: "#475569",
  uncertain: "#7c3aed",
};
export const DEFAULT_MAP_COLOR = "#64748b";

export function mapPointColor(category: string | null | undefined): string {
  if (category && category in CATEGORY_MAP_COLORS) {
    return CATEGORY_MAP_COLORS[category as Category];
  }
  return DEFAULT_MAP_COLOR;
}

/**
 * Conservative precision classification for map rendering. Only exact/building
 * coordinates are shown as precise solid markers; street, approximate and
 * unknown coordinates use a hollow approximate style.
 */
export function isApproximateLocation(accuracy: string | null | undefined): boolean {
  return accuracy !== "exact" && accuracy !== "building";
}

export interface CompanyMapFeatureProperties {
  company_id: number;
  name: string;
  category: Category;
  category_label: string;
  address: string | null;
  district_name: string | null;
  location_accuracy: LocationAccuracy;
  approximate: boolean;
  verification_status: string;
  data_quality_score: number;
  website: string | null;
  has_email: boolean;
  has_phone: boolean;
  primary_email: string | null;
  primary_phone: string | null;
  needs_review: boolean;
}

export type CompanyMapFeature = Feature<Point, CompanyMapFeatureProperties>;

export function companyPointFeature(point: CompanyMapPoint): CompanyMapFeature {
  return {
    type: "Feature",
    id: point.id,
    geometry: {
      type: "Point",
      coordinates: [point.longitude, point.latitude],
    },
    properties: {
      company_id: point.id,
      name: point.name,
      category: point.category,
      category_label: point.category_label,
      address: point.address,
      district_name: point.district_name,
      location_accuracy: point.location_accuracy,
      approximate: isApproximateLocation(point.location_accuracy),
      verification_status: point.verification_status,
      data_quality_score: point.data_quality_score,
      website: point.website,
      has_email: point.has_email,
      has_phone: point.has_phone,
      primary_email: point.primary_email,
      primary_phone: point.primary_phone,
      needs_review: point.needs_review,
    },
  };
}

export function mapPointsToFeatureCollection(
  points: CompanyMapPoint[],
): FeatureCollection<Point, CompanyMapFeatureProperties> {
  return {
    type: "FeatureCollection",
    features: points.map(companyPointFeature),
  };
}
