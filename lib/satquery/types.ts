// Shared SatQuery API types and small helpers used by the workspace hooks.
export type ImageSlot = "image" | "before" | "after" | "evidence" | "beforeEvidence" | "afterEvidence";
export type BBox = [number, number, number, number];
export type ProcessingProvenance = {
  collection: string;
  time_from: string;
  time_to: string;
  mosaicking_order: string;
  sources: Array<{ id: number; datetime: string; data_path: string }>;
  raster_sha256: string;
  description: string;
};
export type Scene = {
  id: string;
  datetime: string;
  cloud_cover: number;
  bbox: number[];
  collection: string;
};
export type QueryPlan = {
  mode: "current" | "change" | "sar" | "landcover";
  index: "ndvi" | "ndwi" | "ndbi";
  before_year: number | null;
  after_year: number | null;
  model: string;
  privacy: { processed_locally: boolean; redacted_categories: string[] };
};
export type TraceStep = { name: string; duration_ms: number; status: "complete" };
export type RasterMetadata = {
  filename: string;
  width: number;
  height: number;
  band_count: number;
  crs: string | null;
};
export type LandcoverAnalysis = {
  answer: string;
  model: string;
  model_sha256: string;
  model_source: string;
  classes: Array<{
    id: number;
    label: string;
    fraction: number;
    color: string;
  }>;
  valid_fraction: number;
  source_sha256: string;
  scene: Scene | null;
  provenance: ProcessingProvenance | null;
  raster: RasterMetadata | null;
  preview_png: string;
  mask_png: string;
  limitations: string[];
};
export type SpectralAnalysis = {
  intent: "vegetation" | "water" | "built_up";
  answer: string;
  confidence: number;
  confidence_kind: "data_quality";
  scene: Scene;
  provenance: ProcessingProvenance;
  statistics: {
    index: "ndvi" | "ndwi" | "ndbi";
    mean: number;
    median: number;
    p10: number;
    p90: number;
    target_threshold?: number;
    units?: string;
    valid_pixels?: number;
    total_pixels?: number;
    target_fraction: number;
    valid_fraction: number;
  };
  limitations: string[];
};
export type ChangeAnalysis = {
  index: "ndvi" | "ndwi" | "ndbi";
  answer: string;
  confidence: number;
  confidence_kind: "data_quality";
  before_scene: Scene;
  after_scene: Scene;
  before_provenance: ProcessingProvenance;
  after_provenance: ProcessingProvenance;
  mean_before: number;
  mean_after: number;
  mean_delta: number;
  gain_fraction: number;
  loss_fraction: number;
  stable_fraction: number;
  valid_fraction: number;
  estimated_gain_km2: number;
  estimated_loss_km2: number;
  limitations: string[];
};
export type InfrastructureHistory = {
  source: string;
  provider_url?: string;
  retrieved_at?: string | null;
  attribution: string;
  records: Array<{
    year: number;
    building_count: number;
    building_area_km2: number;
    road_length_km: number;
    shop_count: number;
    amenity_count: number;
  }>;
  limitations: string[];
};
export type SarAnalysis = {
  intent: "surface_water" | "infrastructure" | "general_backscatter";
  answer: string;
  confidence: number;
  confidence_kind: "data_quality";
  scene: Scene;
  provenance: ProcessingProvenance;
  statistics: {
    mean_vv_db: number;
    mean_vh_db: number;
    mean_vv_vh_difference_db: number;
    low_backscatter_fraction: number;
    strong_backscatter_fraction: number;
    valid_fraction: number;
  };
  limitations: string[];
};
export type GazetteerFeature = {
  properties: Record<string, string | number | null | undefined>;
  geometry?: { coordinates?: unknown };
};
export type PlaceOption = {
  label: string;
  center: [number, number];
  bbox: BBox;
  viewBounds: BBox;
  zoom: number;
  kind: "country" | "state" | "city";
  /** ISO 3166-1 alpha-3 code of the containing country. */
  country: string;
  countryName: string;
  /** True when the analysis box covers the whole country/state outline. */
  coversWhole: boolean;
};

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8004").replace(/\/$/, "");

export function imageProvenance(response: Response): ProcessingProvenance {
  const header = response.headers.get("X-SatQuery-Provenance");
  if (!header) throw new Error("Satellite image source metadata is missing");
  const source = JSON.parse(header) as ProcessingProvenance;
  if (!Array.isArray(source.sources) || !/^[a-f0-9]{64}$/.test(source.raster_sha256))
    throw new Error("Satellite image source metadata is invalid");
  return source;
}

export function apiError(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== "object" || !("detail" in payload)) return fallback;
  if (typeof payload.detail === "string") return payload.detail;
  if (Array.isArray(payload.detail))
    return (
      payload.detail
        .map((item) => (typeof item?.msg === "string" ? item.msg.replace(/^Value error, /, "") : fallback))
        .join("; ") || fallback
    );
  return fallback;
}
