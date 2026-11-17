"use client";
import { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { geometryBBox } from "@/lib/geography";
import { listReports, getReport, deleteReport, saveReport, type SavedReport } from "@/lib/report-history";
import { describeArea, type AreaCity, type AreaState } from "@/lib/area-description";
import { ANALYSIS_ROUTES } from "@/lib/modules";
import { namedPlaces } from "@/lib/question-place";

type ImageSlot = "image" | "before" | "after" | "evidence" | "beforeEvidence" | "afterEvidence";
type BBox = [number, number, number, number];
type ProcessingProvenance = {
  collection: string;
  time_from: string;
  time_to: string;
  mosaicking_order: string;
  sources: Array<{ id: number; datetime: string; data_path: string }>;
  raster_sha256: string;
  description: string;
};
function imageProvenance(response: Response): ProcessingProvenance {
  const header = response.headers.get("X-SatQuery-Provenance");
  if (!header) throw new Error("Satellite image source metadata is missing");
  const source = JSON.parse(header) as ProcessingProvenance;
  if (!Array.isArray(source.sources) || !/^[a-f0-9]{64}$/.test(source.raster_sha256))
    throw new Error("Satellite image source metadata is invalid");
  return source;
}
type Scene = {
  id: string;
  datetime: string;
  cloud_cover: number;
  bbox: number[];
  collection: string;
};
type QueryPlan = {
  mode: "current" | "change" | "sar" | "landcover";
  index: "ndvi" | "ndwi" | "ndbi";
  before_year: number | null;
  after_year: number | null;
  model: string;
  privacy: { processed_locally: boolean; redacted_categories: string[] };
};
type TraceStep = { name: string; duration_ms: number; status: "complete" };
type RasterMetadata = {
  filename: string;
  width: number;
  height: number;
  band_count: number;
  crs: string | null;
};
type LandcoverAnalysis = {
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
type SpectralAnalysis = {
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
type ChangeAnalysis = {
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
type InfrastructureHistory = {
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
type SarAnalysis = {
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
type GazetteerFeature = {
  properties: Record<string, string | number | null | undefined>;
  geometry?: { coordinates?: unknown };
};
type PlaceOption = {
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
const MAX_AOI_DEGREES = 2;
// Use the full outline when it fits the API's 2° limit; otherwise a sample box.
function analysisBox(outline: BBox | null, sample: BBox): [BBox, boolean] {
  if (outline && outline[2] - outline[0] <= MAX_AOI_DEGREES && outline[3] - outline[1] <= MAX_AOI_DEGREES && outline[0] < outline[2])
    return [outline, true];
  return [sample, false];
}
export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8004").replace(
  /\/$/,
  "",
);
function apiError(payload: unknown, fallback: string): string {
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
const nearbyBBox = (longitude: number, latitude: number, delta: number): BBox => [
  Math.max(-180, longitude - delta),
  Math.max(-90, latitude - delta * 0.82),
  Math.min(180, longitude + delta),
  Math.min(90, latitude + delta * 0.82),
];

function useWorkspaceState() {
  const router = useRouter();
  const pathname = usePathname();
  const [savedMapView, setSavedMapView] = useState<{
    center: [number, number];
    zoom: number;
  } | null>(null);

  const [place, setPlace] = useState("");
  const [countryPrompt, setCountryPrompt] = useState("");
  const [locationError, setLocationError] = useState("");
  const [locationDataError, setLocationDataError] = useState("");
  const [locationRetry, setLocationRetry] = useState(0);
  const [reportExporting, setReportExporting] = useState(false);
  const [reportExportError, setReportExportError] = useState("");
  const exportLock = useRef(false);
  const [hasSelectedLocation, setHasSelectedLocation] = useState(false);
  const [showGlobe, setShowGlobe] = useState(true);
  const [mapAccessApproved, setMapAccessApproved] = useState(false);
  const [center, setCenter] = useState<[number, number]>([20, 0]);
  const [mapZoom, setMapZoom] = useState(2);
  const [viewBounds, setViewBounds] = useState<BBox | null>(null);
  const [bbox, setBbox] = useState<BBox>([78.4, 22.4, 79.6, 23.6]);
  const [cloud, setCloud] = useState([18]);
  const [resolution, setResolution] = useState("512");
  const [queryPlan, setQueryPlan] = useState<QueryPlan | null>(null);
  const [question, setQuestion] = useState("Identify the dense built-up area in this region.");
  const [status, setStatus] = useState<"ready" | "searching" | "complete" | "error">("ready");
  const [dateFrom, setDateFrom] = useState("2025-01-01");
  const [dateTo, setDateTo] = useState("2025-03-31");
  const [scene, setScene] = useState<Scene | null>(null);
  const [analysis, setAnalysis] = useState<SpectralAnalysis | null>(null);
  const [beforeYear, setBeforeYear] = useState("2017");
  const [afterYear, setAfterYear] = useState(String(new Date().getFullYear()));
  const [changeIndex, setChangeIndex] = useState<"ndbi" | "ndvi" | "ndwi">("ndbi");
  const [changeAnalysis, setChangeAnalysis] = useState<ChangeAnalysis | null>(null);
  const [infrastructureHistory, setInfrastructureHistory] = useState<InfrastructureHistory | null>(
    null,
  );
  const [sarAnalysis, setSarAnalysis] = useState<SarAnalysis | null>(null);
  const [imageSources, setImageSources] = useState<Record<string, ProcessingProvenance>>({});
  const [images, setImages] = useState<
    Partial<Record<ImageSlot, string>>
  >({});
  const {
    image: imageUrl,
    before: beforeImageUrl,
    after: afterImageUrl,
    evidence: evidenceImageUrl,
    beforeEvidence: beforeEvidenceImageUrl,
    afterEvidence: afterEvidenceImageUrl,
  } = images;
  const [imageErrors, setImageErrors] = useState<Partial<Record<ImageSlot, string>>>({});
  const [searchNotice, setSearchNotice] = useState("");
  const imageRun = useRef(new AbortController());
  const imageJobs = useRef<Partial<Record<ImageSlot, () => Promise<void>>>>({});
  const imageUrls = useRef(new Set<string>());
  const activeRun = useRef<AbortController | null>(null);
  const [runStartedAt, setRunStartedAt] = useState<string | null>(null);
  const [completedAt, setCompletedAt] = useState<string | null>(null);
  const [historyError, setHistoryError] = useState("");
  const [resultQuery, setResultQuery] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState("");
  const [trace, setTrace] = useState<TraceStep[]>([]);
  const [uploadResult, setUploadResult] = useState("");
  const [landcoverAnalysis, setLandcoverAnalysis] = useState<LandcoverAnalysis | null>(null);
  const [placeOptions, setPlaceOptions] = useState<PlaceOption[]>([]);
  const [areaCities, setAreaCities] = useState<AreaCity[]>([]);
  const [areaStates, setAreaStates] = useState<AreaState[]>([]);
  const [selectedKind, setSelectedKind] = useState<PlaceOption["kind"] | null>(null);
  const [selectedOption, setSelectedOption] = useState<PlaceOption | null>(null);
  const [showInfrastructure, setShowInfrastructure] = useState(false);
  const [infrastructureRetry, setInfrastructureRetry] = useState(0);
  const [infrastructureStatus, setInfrastructureStatus] = useState(
    "Off — no street-scale location request is sent",
  );
  const approveMapAccess = () => {
    if (mapAccessApproved) return true;
    const approved = window.confirm(
      "Street maps use public OpenStreetMap tiles. At close zoom, details use an installed, dated local OSM extract where covered; elsewhere they use Overpass (FOSSGIS, with Private.coffee as a backup). The visible map area is sent to public tile services and, outside local coverage, these detail providers. No account, question, uploaded file, or satellite credential is sent. Continue?",
    );
    if (approved) {
      setMapAccessApproved(true);
      setShowInfrastructure(true);
    }
    return approved;
  };
  const toggleInfrastructure = () => {
    if (showInfrastructure) setShowInfrastructure(false);
    else if (approveMapAccess()) setShowInfrastructure(true);
  };
  const bboxLabel = useMemo(() => bbox.map((v) => v.toFixed(4)).join(", "), [bbox]);
  const areaDescription = useMemo(() => describeArea(bbox, areaCities, areaStates), [bbox, areaCities, areaStates]);
  const infrastructureBefore = infrastructureHistory?.records.find(
    (record) => record.year === new Date(changeAnalysis?.before_scene.datetime ?? "").getUTCFullYear(),
  );
  const infrastructureAfter = infrastructureHistory?.records.find(
    (record) => record.year === new Date(changeAnalysis?.after_scene.datetime ?? "").getUTCFullYear(),
  );
  function resolvePlace(label: string, countryOnly = false) {
    if (status === "searching") return false;
    const normalized = label.trim().toLocaleLowerCase();
    const matches = placeOptions.filter((option) => {
      if (countryOnly && option.kind !== "country") return false;
      const full = option.label.toLocaleLowerCase();
      const plain = full.replace(/ — (country|state\/province|city)$/, "");
      return full === normalized || plain === normalized;
    });
    if (matches.length > 1) {
      setLocationError("Multiple locations match. Choose a full country, state/province, or city label from the list.");
      return false;
    }
    const selected = matches[0];
    if (!selected) {
      setLocationError(
        placeOptions.length
          ? "Location not found. Choose a matching name from the list."
          : "The location list is still loading. Please try again in a moment.",
      );
      return false;
    }
    if (pathname === "/") approveMapAccess();
    setShowGlobe(false);
    setLocationError("");
    setPlace(selected.label.replace(/ — (country|state\/province|city)$/, ""));
    if (selected.kind === "country") setCountryPrompt(selected.label.replace(/ — country$/, ""));
    setSavedMapView(null);
    setCenter(selected.center);
    setMapZoom(selected.zoom);
    setViewBounds(selected.viewBounds);
    setBbox(selected.bbox);
    setSelectedKind(selected.kind);
    setSelectedOption(selected);
    setHasSelectedLocation(true);
    setStatus("ready");
    return true;
  }
  useEffect(() => {
    let active = true;
    const load = async (path: string) => {
      const response = await fetch(path, { signal: AbortSignal.timeout(15_000) });
      if (!response.ok) throw new Error("Location data is unavailable");
      const data = await response.json();
      if (!data || typeof data !== "object" || !("features" in data) || !Array.isArray(data.features)) throw new Error("Location data is invalid");
      return data;
    };
    Promise.allSettled([
      load("/data/countries.geojson"), load("/data/states.geojson"), load("/data/cities.geojson"),
    ])
      .then((results) => {
        if (!active) return;
        const [countries, states, cities] = results.map(result => result.status === "fulfilled" ? result.value : { features: [] });
        setLocationDataError(results.some(result => result.status === "rejected") ? "Some location lists could not load. Available locations can still be selected. Retry to load the rest." : "");
        const countryOptions = (countries as { features: GazetteerFeature[] }).features.flatMap(
          (feature) => {
            const p = feature.properties;
            const lat = Number(p.LABEL_Y),
              lon = Number(p.LABEL_X),
              name = String(p.NAME ?? "");
            return name && Number.isFinite(lat) && Number.isFinite(lon)
              ? [
                  {
                    label: `${name} — country`,
                    center: [lat, lon] as [number, number],
                    ...(([box, whole]) => ({ bbox: box, coversWhole: whole }))(
                      analysisBox(geometryBBox(feature.geometry?.coordinates), nearbyBBox(lon, lat, 0.4)),
                    ),
                    viewBounds:
                      geometryBBox(feature.geometry?.coordinates) ?? nearbyBBox(lon, lat, 5),
                    zoom: 4,
                    kind: "country" as const,
                    country: String(p.ADM0_A3 ?? ""),
                    countryName: name,
                  },
                ]
              : [];
          },
        );
        const stateOptions = (states as { features: GazetteerFeature[] }).features.flatMap(
          (feature) => {
            const p = feature.properties;
            const lat = Number(p.latitude),
              lon = Number(p.longitude),
              name = String(p.name ?? ""),
              country = String(p.admin ?? "");
            return name && Number.isFinite(lat) && Number.isFinite(lon)
              ? [
                  {
                    label: `${name}, ${country} — state/province`,
                    center: [lat, lon] as [number, number],
                    ...(([box, whole]) => ({ bbox: box, coversWhole: whole }))(
                      analysisBox(geometryBBox(feature.geometry?.coordinates), nearbyBBox(lon, lat, 0.22)),
                    ),
                    viewBounds:
                      geometryBBox(feature.geometry?.coordinates) ?? nearbyBBox(lon, lat, 1.5),
                    zoom: 6,
                    kind: "state" as const,
                    country: String(p.adm0_a3 ?? ""),
                    countryName: country,
                  },
                ]
              : [];
          },
        );
        const cityOptions = (cities as { features: GazetteerFeature[] }).features.flatMap(
          (feature) => {
            const p = feature.properties;
            const lat = Number(p.latitude),
              lon = Number(p.longitude),
              name = String(p.name ?? ""),
              country = String(p.adm0name ?? "");
            return name && Number.isFinite(lat) && Number.isFinite(lon)
              ? [
                  {
                    label: `${name}, ${country} — city`,
                    center: [lat, lon] as [number, number],
                    bbox: nearbyBBox(lon, lat, 0.065),
                    coversWhole: false,
                    viewBounds: nearbyBBox(lon, lat, 0.12),
                    zoom: 9,
                    kind: "city" as const,
                    country: String(p.adm0_a3 ?? ""),
                    countryName: country,
                  },
                ]
              : [];
          },
        );
        const cityCounts = new Map<string, number>();
        cityOptions.forEach(option => cityCounts.set(option.label, (cityCounts.get(option.label) ?? 0) + 1));
        const distinctCities = cityOptions.map(option => cityCounts.get(option.label)! > 1
          ? { ...option, label: option.label.replace(" — city", ` (${option.center[0].toFixed(3)}, ${option.center[1].toFixed(3)}) — city`) }
          : option);
        setPlaceOptions([...countryOptions, ...stateOptions, ...distinctCities]);
        setAreaStates((states as { features: AreaState[] }).features);
        setAreaCities((cities as { features: GazetteerFeature[] }).features.flatMap((feature) => {
          const p = feature.properties;
          const lat = Number(p.latitude), lon = Number(p.longitude);
          return Number.isFinite(lat) && Number.isFinite(lon) && p.name
            ? [{ name: String(p.name), admin1: String(p.adm1name ?? ""), country: String(p.adm0name ?? ""), lat, lon }]
            : [];
        }));
      })
      .catch(() => { if (active) setLocationDataError("Location data could not load. Retry to recover place search."); });
    return () => {
      active = false;
    };
  }, [locationRetry]);
  useEffect(() => () => {
    activeRun.current?.abort();
    imageRun.current.abort();
    imageUrls.current.forEach(url => URL.revokeObjectURL(url));
  }, []);

  function loadImage(slot: ImageSlot, label: string, endpoint: string, body: object) {
    const controller = imageRun.current;
    const job = async () => {
      if (controller.signal.aborted) return;
      setImageErrors(errors => ({ ...errors, [slot]: undefined }));
      try {
        const response = await fetch(`${API_URL}${endpoint}`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(60_000)]),
        });
        if (!response.ok) throw new Error(`Image retrieval failed (${response.status})`);
        const source = imageProvenance(response);
        const blob = await response.blob();
        if (controller.signal.aborted) return;
        const url = URL.createObjectURL(blob);
        imageUrls.current.add(url);
        setImageSources(sources => ({ ...sources, [label]: source }));
        setImages(current => ({ ...current, [slot]: url }));
      } catch (cause) {
        if (!controller.signal.aborted) setImageErrors(errors => ({ ...errors,
          [slot]: cause instanceof Error ? cause.message : "Image unavailable",
        }));
      }
    };
    imageJobs.current[slot] = job;
    void job();
  }

  async function request(url: string, init: RequestInit, timeout = 130_000) {
    const controller = activeRun.current;
    try {
      return await fetch(url, {
        ...init,
        signal: AbortSignal.any([
          ...(controller ? [controller.signal] : []),
          AbortSignal.timeout(timeout),
        ]),
      });
    } catch (cause) {
      if (controller?.signal.aborted) throw controller.signal.reason;
      if (cause instanceof DOMException && cause.name === "TimeoutError")
        throw new Error("The provider request timed out. Retry with a smaller area or shorter window.");
      throw cause;
    }
  }
  function failureMessage(cause: unknown, fallback: string): string {
    const reason = activeRun.current?.signal.aborted ? activeRun.current.signal.reason : cause;
    return reason instanceof Error ? reason.message : fallback;
  }
  async function execute(work: () => Promise<void>) {
    // A ref closes the gap before React renders disabled buttons.
    if (activeRun.current) return;
    const controller = new AbortController();
    activeRun.current = controller;
    setRunStartedAt(new Date().toISOString());
    setCompletedAt(null);
    setHistoryError("");
    const deadline = window.setTimeout(() => controller.abort(new Error("Analysis timed out. Retry with a smaller area or shorter window.")), 300_000);
    try {
      await work();
    } catch (cause) {
      setError(failureMessage(cause, "Analysis failed. Retry the request."));
      setStatus("error");
    } finally {
      window.clearTimeout(deadline);
      controller.abort();
      if (activeRun.current === controller) activeRun.current = null;
      setStatus((value) => value === "searching" ? "error" : value);
    }
  }
  function cancelRun() {
    activeRun.current?.abort(new Error("Analysis cancelled. You can start another run."));
  }

  function clearResultImages() {
    imageRun.current.abort();
    imageRun.current = new AbortController();
    imageJobs.current = {};
    imageUrls.current.forEach(url => URL.revokeObjectURL(url));
    imageUrls.current.clear();
    setImageErrors({});
    setSearchNotice("");
    setImages({});
    setImageSources({});
    setResultQuery(null);
    setLandcoverAnalysis(null);
    setUploadResult("");
  }
  async function runSmartQuery() {
    if (status === "searching" || !hasSelectedLocation || question.trim().length < 3) return;
    const mentioned = namedPlaces(question, placeOptions.filter(option => option.kind === "city").map(option => option.label));
    const namedCities = placeOptions.filter(option => mentioned.includes(option.label));
    const distinctNames = new Set(namedCities.map(option => option.label.split(",")[0].toLocaleLowerCase()));
    if (distinctNames.size > 1) {
      setError("This question names multiple places. Choose one location and ask separately for each area.");
      return;
    }
    if (namedCities.length && !namedCities.some(option => option.label.replace(/ — city$/, "") === place)) {
      setError(`This question names ${namedCities[0].label.split(",")[0]}. Select that location before running the analysis.`);
      return;
    }
    setStatus("searching");
    setError("");
    setQueryPlan(null);
    setTrace([]);
    setScene(null);
    setAnalysis(null);
    setChangeAnalysis(null);
    setSarAnalysis(null);
    setInfrastructureHistory(null);
    clearResultImages();
    const started = performance.now();
    try {
      const response = await request(`${API_URL}/api/analysis/plan`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, context_index: queryPlan?.mode === "current" || queryPlan?.mode === "change" ? queryPlan.index : undefined }),
      });
      const payload = (await response.json()) as QueryPlan | { detail?: string };
      if (!response.ok) throw new Error(apiError(payload, "Question planning failed"));
      const plan = payload as QueryPlan;
      const destination = ANALYSIS_ROUTES[plan.mode];
      if (typeof destination !== "string") throw new Error("Unsupported analysis plan");
      setQueryPlan(plan);
      router.push(destination);
      const planStep: TraceStep = {
        name: `Local LLM plan · ${plan.model}`,
        duration_ms: Math.round(performance.now() - started),
        status: "complete",
      };
      if (plan.mode === "change") {
        const before = String(plan.before_year ?? Number(beforeYear));
        const after = String(plan.after_year ?? Number(afterYear));
        setBeforeYear(before);
        setAfterYear(after);
        setChangeIndex(plan.index);
        await runChangeAnalysis(before, after, plan.index, plan);
      } else if (plan.mode === "landcover") {
        await runLandcover(undefined, plan);
      } else if (plan.mode === "sar") {
        await runSarAnalysis(plan.index, plan);
      } else {
        if (plan.index === "ndvi" || plan.index === "ndwi" || plan.index === "ndbi")
          setChangeIndex(plan.index);
        await runAnalysis(plan.index, plan);
      }
      setTrace((steps) => [planStep, ...steps]);
    } catch (cause) {
      setError(failureMessage(cause, "Question planning failed"));
      setStatus("error");
    }
  }
  // The API accepts at most a 366-day window; keep the most recent part of a longer range.
  function observationWindow() {
    const start = new Date(`${dateTo}T00:00:00Z`);
    start.setUTCDate(start.getUTCDate() - 366);
    const clampedFrom = start.toISOString().slice(0, 10);
    const clamped = dateFrom < clampedFrom;
    setSearchNotice(clamped ? `Date range exceeds 366 days; searched the most recent window ${clampedFrom} → ${dateTo}.` : "");
    return { date_from: clamped ? clampedFrom : dateFrom, date_to: dateTo };
  }
  async function runAnalysis(analysisIndex?: QueryPlan["index"], plan: QueryPlan | null = null) {
    setQueryPlan(plan);
    setStatus("searching");
    setError("");
    setScene(null);
    setAnalysis(null);
    setTrace([]);
    setChangeAnalysis(null);
    setInfrastructureHistory(null);
    setSarAnalysis(null);
    clearResultImages();
    const searchBody = {
      west: bbox[0],
      south: bbox[1],
      east: bbox[2],
      north: bbox[3],
      ...observationWindow(),
      max_cloud_cover: cloud[0],
    };
    try {
      const searchStarted = performance.now();
      const search = async () => {
        const response = await request(`${API_URL}/api/satellite/search`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(searchBody),
        });
        if (!response.ok) {
          const body = await response.json().catch(() => null) as { detail?: unknown } | null;
          const detail = Array.isArray(body?.detail)
            ? body.detail.map((item: { msg?: string }) => item.msg?.replace(/^Value error, /, "")).filter(Boolean).join("; ")
            : typeof body?.detail === "string" ? body.detail : "";
          throw new Error(`Scene search failed (${response.status})${detail ? `: ${detail}` : ""}`);
        }
        return await response.json() as Scene[];
      };
      let scenes = await search();
      if (!scenes.length && searchBody.max_cloud_cover < 50) {
        searchBody.max_cloud_cover = 50;
        setSearchNotice("Auto-relaxed cloud threshold to find available scene (50%).");
        scenes = await search();
      }
      if (!scenes.length) {
        const from = new Date(`${dateFrom}T00:00:00Z`);
        const to = new Date(`${dateTo}T00:00:00Z`);
        from.setUTCDate(from.getUTCDate() - 30);
        to.setUTCDate(to.getUTCDate() + 30);
        searchBody.date_from = from.toISOString().slice(0, 10);
        searchBody.date_to = new Date(Math.min(to.getTime(), Date.now())).toISOString().slice(0, 10);
        setSearchNotice(`Auto-expanded the search by up to 30 days on each side; cloud threshold ${searchBody.max_cloud_cover}%.`);
        scenes = await search();
      }
      if (!scenes.length) throw new Error("No Sentinel-2 scenes found after relaxing clouds and expanding dates. Try another area or period.");
      const selected = scenes[0];
      const searchStep: TraceStep = {
        name: "CDSE STAC scene search",
        duration_ms: Math.round(performance.now() - searchStarted),
        status: "complete",
      };
      const analysisStarted = performance.now();
      const analysisResponse = await request(`${API_URL}/api/analysis/question`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...searchBody,
          width: Number(resolution),
          height: Number(resolution),
          scene_id: selected.id,
          question,
          analysis_index: analysisIndex,
        }),
      });
      const analysisPayload = (await analysisResponse.json()) as
        | SpectralAnalysis
        | { detail?: string };
      if (!analysisResponse.ok)
        throw new Error(apiError(analysisPayload, "Verified analysis failed"));
      const analysisStep: TraceStep = {
        name: "Verified spectral analysis",
        duration_ms: Math.round(performance.now() - analysisStarted),
        status: "complete",
      };
      const verified = analysisPayload as SpectralAnalysis;
      setTrace([searchStep, analysisStep]);
      setScene(selected);
      setAnalysis(verified);
      setResultQuery({
        bbox,
        analysis_mode: "current",
        question,
        date_from: searchBody.date_from,
        date_to: searchBody.date_to,
        max_cloud_cover: searchBody.max_cloud_cover,
        resolution: Number(resolution),
        analysis_index: verified.statistics.index,
      });
      setCompletedAt(new Date().toISOString());
      setStatus("complete");
      const imageBody = { ...searchBody, width: Number(resolution), height: Number(resolution), scene_id: selected.id };
      loadImage("image", "Image", "/api/satellite/image", imageBody);
      loadImage("evidence", "Evidence", "/api/satellite/image", { ...imageBody, render: verified.statistics.index });
    } catch (cause) {
      setError(failureMessage(cause, "Satellite request failed"));
      setStatus("error");
    }
  }

  async function runChangeAnalysis(before = beforeYear, after = afterYear, index = changeIndex, plan: QueryPlan | null = null) {
    setQueryPlan(plan);
    setStatus("searching");
    setError("");
    setScene(null);
    setAnalysis(null);
    setChangeAnalysis(null);
    setInfrastructureHistory(null);
    setSarAnalysis(null);
    setTrace([]);
    clearResultImages();
    const currentYear = new Date().getFullYear();
    const today = new Date().toISOString().slice(0, 10);
    const yearEnd = (year: string) => (Number(year) === currentYear ? today : `${year}-12-31`);
    const requestBody = {
      west: bbox[0],
      south: bbox[1],
      east: bbox[2],
      north: bbox[3],
      before_from: `${before}-01-01`,
      before_to: yearEnd(before),
      after_from: `${after}-01-01`,
      after_to: yearEnd(after),
      max_cloud_cover: cloud[0],
      index,
      threshold: 0.12,
      width: Number(resolution) || 512,
      height: Number(resolution) || 512,
    };
    try {
      const analysisStarted = performance.now();
      const response = await request(`${API_URL}/api/analysis/change`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestBody),
      });
      const payload = (await response.json()) as ChangeAnalysis | { detail?: string };
      if (!response.ok) throw new Error(apiError(payload, "Change analysis failed"));
      const result = payload as ChangeAnalysis;
      const comparisonStep: TraceStep = {
        name: `${index.toUpperCase()} bi-temporal change`,
        duration_ms: Math.round(performance.now() - analysisStarted),
        status: "complete",
      };
      setChangeAnalysis(result);
      setScene(result.after_scene);
      setResultQuery({ bbox, analysis_mode: "change", question, ...requestBody, render_resolution: Number(resolution) });
      setTrace([comparisonStep]);
      setCompletedAt(new Date().toISOString());
      setStatus("complete");
      for (const period of ["before", "after"] as const) {
        const periodBody = {
          west: bbox[0], south: bbox[1], east: bbox[2], north: bbox[3],
          date_from: period === "before" ? requestBody.before_from : requestBody.after_from,
          date_to: period === "before" ? requestBody.before_to : requestBody.after_to,
          max_cloud_cover: cloud[0], width: Number(resolution), height: Number(resolution),
          scene_id: result[`${period}_scene`].id,
        };
        const label = period === "before" ? "Before" : "After";
        loadImage(period, label, "/api/satellite/image", periodBody);
        // Signal-specific evidence so the change view differs by selected index.
        loadImage(`${period}Evidence`, `${label} ${index.toUpperCase()}`, "/api/satellite/image", { ...periodBody, render: index });
      }
      const historyController = imageRun.current;
      void fetch(`${API_URL}/api/infrastructure/history`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          west: bbox[0],
          south: bbox[1],
          east: bbox[2],
          north: bbox[3],
          year_from: Number(before),
          year_to: Number(after),
        }),
        signal: AbortSignal.any([historyController.signal, AbortSignal.timeout(15_000)]),
      })
        .then(async (historyResponse) => {
          if (!historyResponse.ok) throw new Error(apiError(await historyResponse.json(), "Mapping history is unavailable for this area or period."));
          const history = (await historyResponse.json()) as InfrastructureHistory;
          if (!historyController.signal.aborted) setInfrastructureHistory(history);
        })
        .catch((cause) => {
          if (!historyController.signal.aborted) setHistoryError(cause instanceof Error ? cause.message : "Optional mapping history is unavailable. Satellite change measurements remain usable.");
        });
    } catch (cause) {
      setError(failureMessage(cause, "Change analysis failed"));
      setStatus("error");
    }
  }
  async function runSarAnalysis(analysisIndex?: QueryPlan["index"], plan: QueryPlan | null = null) {
    setQueryPlan(plan);
    setStatus("searching");
    setError("");
    setScene(null);
    setAnalysis(null);
    setChangeAnalysis(null);
    setInfrastructureHistory(null);
    setSarAnalysis(null);
    setTrace([]);
    clearResultImages();
    const requestBody = {
      west: bbox[0],
      south: bbox[1],
      east: bbox[2],
      north: bbox[3],
      ...observationWindow(),
      max_cloud_cover: cloud[0],
      width: Number(resolution) || 512,
      height: Number(resolution) || 512,
      question,
      analysis_index: analysisIndex,
    };
    try {
      const analysisStarted = performance.now();
      const response = await request(`${API_URL}/api/analysis/sar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestBody),
      });
      const payload = (await response.json()) as SarAnalysis | { detail?: string };
      if (!response.ok) throw new Error(apiError(payload, "SAR analysis failed"));
      const result = payload as SarAnalysis;
      setTrace([{ name: "Sentinel-1 terrain-corrected SAR analysis", duration_ms: Math.round(performance.now() - analysisStarted), status: "complete" }]);
      setSarAnalysis(result);
      setScene(result.scene);
      setResultQuery({
        bbox,
        analysis_mode: "sar",
        ...requestBody,
        render_resolution: Number(resolution),
      });
      setCompletedAt(new Date().toISOString());
      setStatus("complete");
      loadImage("image", "Radar", "/api/satellite/sar-image", { ...requestBody, scene_id: result.scene.id });
    } catch (cause) {
      setError(failureMessage(cause, "SAR analysis failed"));
      setStatus("error");
    }
  }

  async function runLandcover(file?: File, plan: QueryPlan | null = null) {
    setQueryPlan(plan);
    setStatus("searching");
    setError("");
    setScene(null);
    setAnalysis(null);
    setChangeAnalysis(null);
    setSarAnalysis(null);
    setInfrastructureHistory(null);
    setTrace([]);
    clearResultImages();
    if (file && file.size > 50 * 1024 * 1024) {
      setUploadResult("Rejected: file is larger than 50 MiB");
      setError("File is larger than 50 MiB");
      setStatus("error");
      return;
    }
    if (file) {
      setQueryPlan(null);
      setUploadResult("Analyzing locally…");
    }
    const requestBody = {
      west: bbox[0],
      south: bbox[1],
      east: bbox[2],
      north: bbox[3],
      ...observationWindow(),
      max_cloud_cover: cloud[0],
      width: 512,
      height: 512,
    };
    const form = new FormData();
    if (file) form.append("file", file);
    const started = performance.now();
    try {
      const response = await request(
        `${API_URL}${file ? "/api/uploads/geotiff/analyze" : "/api/analysis/landcover"}`,
        {
          method: "POST",
          headers: file ? undefined : { "Content-Type": "application/json" },
          body: file ? form : JSON.stringify(requestBody),
        },
      );
      const payload = (await response.json()) as LandcoverAnalysis & {
        detail?: unknown;
      };
      if (!response.ok) throw new Error(apiError(payload, "Land-cover analysis failed"));
      setLandcoverAnalysis(payload);
      setScene(payload.scene);
      setImageSources(payload.provenance ? { Image: payload.provenance } : {});
      setImages({ image: payload.preview_png, evidence: payload.mask_png });
      setResultQuery(
        file
          ? {
              analysis_mode: "landcover",
              source: "uploaded_geotiff",
              filename: file.name,
              sha256: payload.source_sha256,
              analysis_resolution: 512,
            }
          : {
              bbox,
              analysis_mode: "landcover",
              source: "sentinel-2",
              question,
              ...requestBody,
            },
      );
      setTrace([
        {
          name: "Local DeepLabV3+ land-cover segmentation",
          duration_ms: Math.round(performance.now() - started),
          status: "complete",
        },
      ]);
      if (file)
        setUploadResult(
          `${file.name}: analyzed locally · ${payload.raster?.width}×${payload.raster?.height} source pixels`,
        );
      setCompletedAt(new Date().toISOString());
      setStatus("complete");
    } catch (cause) {
      const message = failureMessage(cause, "Land-cover analysis failed");
      setError(message);
      setStatus("error");
      if (file) setUploadResult(`Rejected: ${message}`);
    }
  }
  const [history, setHistory] = useState<SavedReport[]>([]);
  const [historyStorageError, setHistoryStorageError] = useState("");
  const refreshHistory = () =>
    listReports().then(setHistory).catch(() => setHistoryStorageError("Saved history is unavailable in this browser (private window or blocked storage)."));
  useEffect(() => { void refreshHistory(); }, []);
  const buildReportRef = useRef<() => Promise<Record<string, unknown>>>(async () => ({}));
  useEffect(() => { buildReportRef.current = buildReport; });
  // Save each completed run; re-save as late images arrive (same id overwrites).
  useEffect(() => {
    if (status !== "complete" || !completedAt || !resultQuery) return;
    const timer = window.setTimeout(() => {
      buildReportRef.current()
        .then((report) => saveReport({
          id: completedAt,
          saved_at: completedAt,
          // Label from the analysed box itself, not the (editable) search text.
          place: Array.isArray(resultQuery.bbox) && resultQuery.bbox.length === 4
            ? describeArea(resultQuery.bbox as BBox, areaCities, areaStates).near || "Selected area"
            : "Uploaded file",
          mode: typeof resultQuery.analysis_mode === "string" ? resultQuery.analysis_mode : "analysis",
          summary: (landcoverAnalysis ?? changeAnalysis ?? sarAnalysis ?? analysis)?.answer ?? "Completed analysis",
          report,
        }))
        .then(refreshHistory)
        .catch(() => setHistoryStorageError("This result could not be saved to history. Download the JSON report to keep it."));
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [status, completedAt, resultQuery, images, analysis, changeAnalysis, sarAnalysis, landcoverAnalysis, areaCities, areaStates]);
  async function openSavedReport(id: string) {
    const saved = await getReport(id);
    if (!saved || activeRun.current) return;
    const report = saved.report as Partial<{
      started_at: string | null; completed_at: string | null; scene: Scene | null;
      query: Record<string, unknown> | null; question_plan: QueryPlan | null; execution_trace: TraceStep[];
      verified_analysis: SpectralAnalysis | null; verified_change_analysis: ChangeAnalysis | null;
      mapped_infrastructure_history: InfrastructureHistory | null; verified_sar_analysis: SarAnalysis | null;
      model_landcover_analysis: LandcoverAnalysis | null; rendered_image_sources: Record<string, ProcessingProvenance>;
      rendered_images: Partial<Record<ImageSlot, string>>; optional_history_error: string | null;
    }>;
    imageRun.current.abort();
    imageRun.current = new AbortController();
    setError("");
    setSearchNotice("");
    setImageErrors({});
    setPlace(saved.place);
    setRunStartedAt(report.started_at ?? null);
    setCompletedAt(report.completed_at ?? saved.saved_at);
    setScene(report.scene ?? null);
    setResultQuery(report.query ?? null);
    setQueryPlan(report.question_plan ?? null);
    setTrace(report.execution_trace ?? []);
    setAnalysis(report.verified_analysis ?? null);
    setChangeAnalysis(report.verified_change_analysis ?? null);
    setInfrastructureHistory(report.mapped_infrastructure_history ?? null);
    setSarAnalysis(report.verified_sar_analysis ?? null);
    setLandcoverAnalysis(report.model_landcover_analysis ?? null);
    setImageSources(report.rendered_image_sources ?? {});
    setImages(report.rendered_images ?? {});
    setHistoryError(report.optional_history_error ?? "");
    setStatus("complete");
  }
  async function removeSavedReport(id: string) {
    await deleteReport(id).catch(() => undefined);
    await refreshHistory();
  }
  async function downloadSavedReport(id: string) {
    const saved = await getReport(id);
    if (!saved) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(saved.report, null, 2)], { type: "application/json" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `satquery-${saved.mode}-${saved.saved_at.slice(0, 19).replace(/:/g, "")}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  }
  async function buildReport() {
    // Capture the completed run before awaiting local Blob reads. These URLs
    // never point at imagery providers; include them for an offline evidence view.
    const report = {
      generated_at: new Date().toISOString(),
      started_at: runStartedAt,
      completed_at: completedAt,
      optional_history_error: historyError || null,
      rendered_image_sources: imageSources,
      rendered_image_errors: imageErrors,
      scene,
      query: resultQuery,
      question_plan: queryPlan,
      execution_trace: trace,
      verified_analysis: analysis,
      verified_change_analysis: changeAnalysis,
      mapped_infrastructure_history: infrastructureHistory,
      verified_sar_analysis: sarAnalysis,
      model_landcover_analysis: landcoverAnalysis,
    };
    const localImages = Object.entries(images);
    const artifacts = Object.fromEntries(await Promise.all(localImages.map(async ([name, source]) => {
      if (source.startsWith("data:image/png;base64,")) return [name, source];
      if (!source.startsWith("blob:")) throw new Error("Report image is not a local artifact");
      const response = await fetch(source);
      const blob = await response.blob();
      const encoded = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => typeof reader.result === "string" ? resolve(reader.result) : reject(new Error("Could not encode the local evidence image"));
        reader.onerror = () => reject(new Error("Could not read the local evidence image"));
        reader.readAsDataURL(blob);
      });
      return [name, encoded];
    })));
    return { ...report, rendered_images: artifacts };
  }
  async function downloadReport() {
    if (!resultQuery || exportLock.current) return;
    exportLock.current = true;
    setReportExporting(true);
    setReportExportError("");
    try {
    const full = await buildReport();
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(full, null, 2)], { type: "application/json" }),
    );
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `satquery-${scene?.id ?? "uploaded-landcover"}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
    } catch (cause) {
      setReportExportError(cause instanceof Error ? cause.message : "Could not export the report. Retry the download.");
    } finally {
      exportLock.current = false;
      setReportExporting(false);
    }
  }
  return {
    place,
    setPlace,
    countryPrompt,
    setCountryPrompt,
    locationError,
    locationDataError,
    retryLocations: () => setLocationRetry(value => value + 1),
    reportExporting,
    reportExportError,
    hasSelectedLocation,
    setHasSelectedLocation,
    showGlobe,
    setShowGlobe,
    mapAccessApproved,
    center,
    mapZoom,
    viewBounds,
    bbox,
    setBbox,
    bboxLabel,
    areaDescription,
    history,
    historyStorageError,
    openSavedReport,
    removeSavedReport,
    downloadSavedReport,
    selectedKind,
    selectedOption,
    describeBBox: (box: BBox) => describeArea(box, areaCities, areaStates),
    cloud,
    setCloud,
    resolution,
    setResolution,
    question,
    setQuestion,
    status,
    setStatus,
    dateFrom,
    setDateFrom,
    dateTo,
    setDateTo,
    scene,
    analysis,
    beforeYear,
    setBeforeYear,
    afterYear,
    setAfterYear,
    changeIndex,
    setChangeIndex,
    changeAnalysis,
    infrastructureHistory,
    sarAnalysis,
    imageSources,
    imageErrors,
    searchNotice,
    retryImage: (slot: ImageSlot) => { void imageJobs.current[slot]?.(); },
    imageUrl,
    beforeImageUrl,
    afterImageUrl,
    evidenceImageUrl,
    beforeEvidenceImageUrl,
    afterEvidenceImageUrl,
    resultQuery,
    error,
    trace,
    uploadResult,
    landcoverAnalysis,
    placeOptions,
    showInfrastructure,
    infrastructureRetry,
    setInfrastructureRetry,
    infrastructureStatus,
    setInfrastructureStatus,
    queryPlan,
    setQueryPlan,
    approveMapAccess,
    toggleInfrastructure,
    resolvePlace,
    runSmartQuery: () => execute(runSmartQuery),
    runAnalysis: (index?: QueryPlan["index"]) => execute(() => runAnalysis(index)),
    runChangeAnalysis: () => execute(() => runChangeAnalysis()),
    runSarAnalysis: (index?: QueryPlan["index"]) => execute(() => runSarAnalysis(index)),
    runLandcover: (file?: File) => execute(() => runLandcover(file)),
    cancelRun,
    completedAt,
    historyError,
    downloadReport,
    infrastructureBefore,
    infrastructureAfter,
    savedMapView,
    setSavedMapView,
  };
}

const WorkspaceContext = createContext<ReturnType<typeof useWorkspaceState> | null>(null);

export function SatQueryProvider({ children }: { children: ReactNode }) {
  const workspace = useWorkspaceState();
  return <WorkspaceContext.Provider value={workspace}>{children}</WorkspaceContext.Provider>;
}

export function useSatQuery() {
  const workspace = useContext(WorkspaceContext);
  if (!workspace) throw new Error("SatQuery workspace provider is missing");
  return workspace;
}
