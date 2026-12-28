"use client";
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { dropWorkspace, handOff, hasHandoff, notifyOutput, publishWorkspace, subscribeHandoffs, takeHandoff, useWorkspaceAt } from "@/components/module-jobs";
import { geometryBBox, matchPlaces } from "@/lib/geography";
import { findCountry, type CountryGeometry } from "@/lib/country-shape";
import { clearSavedLocations, locationKey } from "@/lib/module-location";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { fetchPreview } from "@/lib/preview";
import { describeArea, type AreaCity, type AreaState } from "@/lib/area-description";
import { ANALYSIS_ROUTES } from "@/lib/modules";
import type { AskPlan } from "@/components/ask-handoff";
import { pageKey, urlForKey } from "@/lib/routes";
import { isAreaReady } from "@/lib/area-guard";
import { plainLimitations } from "@/lib/plain-text";
import { fullCountryName } from "@/lib/country-names";
import { periodProblem, yearsProblem } from "@/lib/period";
import { englishOnly, withLocal } from "@/lib/local-names";
import { OPEN_SEA_MESSAGE, sceneSearchError } from "@/lib/result-summary";
import { OPTICAL_QUESTIONS, SAR_QUESTIONS, SAR_SEA, isHighlightIndex, type OpticalQuestionId, type SarQuestionId } from "@/lib/questions";
import { buildModuleReport, reportArea } from "@/lib/module-report";
import { aroundBox, boxSide, coarserLine, isLightServer, readyFor, readyPlaces, savedLine, savedOn, type ReadyPlace } from "@/lib/ready";
import { COPERNICUS, NATURAL_EARTH, OSM, blobToDataUrl, fullHdPicture, newReportId, saveReport, toDataUrl, type ReportChart, type ReportInput } from "@/lib/reports";

const MODULE_NAMES: Record<string, string> = { current: "Land & change · Greenness today", change: "Land & change · Before / after", sar: "Floods · Radar measurements", landcover: "Land & change · Land types" };
const INDEX_LABELS = { ndvi: "Vegetation", ndwi: "Surface water", ndbi: "Built-up", mndwi: "Open water", ndmi: "Leaf moisture", bsi: "Bare soil" } as const;
const round = (value: number) => Math.round(value * 100) / 100;

function isoDay(offsetDays: number) {
  const day = new Date(Date.now() + offsetDays * 86_400_000);
  return day.toISOString().slice(0, 10);
}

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
  provider?: string;
  provider_label?: string;
  attribution?: string;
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
/** Milliseconds for timing a step (called only from event handlers). */
const clock = () => performance.now();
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
    name?: string | null;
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
  // Official ESA WorldCover map for the box (reference answer); missing when it could not be read.
  reference?: {
    source: string;
    source_url: string;
    year: number;
    official_accuracy: number;
    valid_fraction: number;
    classes: Array<{ code: number; name: string; color: string; fraction: number }>;
    group_fractions: number[];
    map_png: string;
    model_agreement: number | null;
    note: string;
  } | null;
};
type SpectralAnalysis = {
  intent: "vegetation" | "water" | "built_up" | "dense_vegetation" | "leaf_moisture" | "open_water" | "bare_soil";
  question_id?: OpticalQuestionId;
  answer: string;
  confidence: number;
  confidence_kind: "data_quality";
  scene: Scene;
  provenance: ProcessingProvenance;
  statistics: {
    index: keyof typeof INDEX_LABELS;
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
    target_direction?: "above" | "below";
    target_label?: string | null;
    region_label?: string | null;
    region_fraction?: number | null;
    secondary_label?: string | null;
    secondary_fraction?: number | null;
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
    building_area_km2: number | null;
    road_length_km: number;
    shop_count: number;
    amenity_count: number;
  }>;
  limitations: string[];
  method?: string;
  explanation?: string;
  box_area_km2?: number | null;
};
type SarAnalysis = {
  intent: "surface_water" | "infrastructure" | "general_backscatter" | "open_water" | "vegetation" | "radar_change" | "sea";
  question_id?: SarQuestionId;
  before_scene?: Scene | null;
  map_png?: string | null;
  map_legend?: Array<{ label: string; color: string }>;
  extra?: Record<string, number>;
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
    target_fraction?: number | null;
    target_label?: string | null;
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
/** One module page's own place choice (country, state/city, box and map view). */
type ModuleLocation = {
  place: string;
  countryPrompt: string;
  locationError: string;
  hasSelectedLocation: boolean;
  center: [number, number];
  mapZoom: number;
  viewBounds: BBox | null;
  bbox: BBox;
  selectedKind: PlaceOption["kind"] | null;
  selectedOption: PlaceOption | null;
  savedMapView: { center: [number, number]; zoom: number } | null;
};
const DEFAULT_LOCATION: ModuleLocation = {
  place: "",
  countryPrompt: "",
  locationError: "",
  hasSelectedLocation: false,
  center: [20, 0],
  mapZoom: 2,
  viewBounds: null,
  bbox: [78.4, 22.4, 79.6, 23.6],
  selectedKind: null,
  selectedOption: null,
  savedMapView: null,
};
const browserStorage = () => {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
};
// Every page opens empty on a new visit (Naman: no old country, box or result on open).
// Places live in memory only, so they survive moving between pages during this visit,
// and old saved places from earlier versions are removed once.
let oldPlacesCleared = false;
const startLocations = (): Record<string, ModuleLocation> => {
  if (!oldPlacesCleared) {
    oldPlacesCleared = true;
    clearSavedLocations(browserStorage(), ["satquery.box.v1:"]);
  }
  return {};
};
const MAX_AOI_DEGREES = 2;
// Use the full outline when it fits the API's 2° limit; otherwise a sample box.
function analysisBox(outline: BBox | null, sample: BBox): [BBox, boolean] {
  if (outline && outline[2] - outline[0] <= MAX_AOI_DEGREES && outline[3] - outline[1] <= MAX_AOI_DEGREES && outline[0] < outline[2])
    return [outline, true];
  return [sample, false];
}
export { API_URL };
const nearbyBBox = (longitude: number, latitude: number, delta: number): BBox => [
  Math.max(-180, longitude - delta),
  Math.max(-90, latitude - delta * 0.82),
  Math.min(180, longitude + delta),
  Math.min(90, latitude + delta * 0.82),
];

function useWorkspaceState(pagePath: string) {
  const router = useRouter();
  // The page this workspace belongs to (each module page has its own, kept alive in the background).
  const pathname = pagePath;
  // Each module page keeps its OWN country / place / box (Naman: choosing Pakistan in Farm health
  // must not change Optical Analysis). The slice is keyed by the page path and remembered per page.
  const moduleKey = locationKey(pathname);
  // Each workspace belongs to one fixed page (kept-pages keys it by path), so the key never changes.
  const moduleKeyRef = useRef(moduleKey);
  // Starts empty: nothing chosen, the map shows the whole Earth.
  const [locations, setLocations] = useState<Record<string, ModuleLocation>>(startLocations);
  const loc = locations[moduleKey] ?? DEFAULT_LOCATION;
  const patchLocation = useCallback((patch: Partial<ModuleLocation>, key = moduleKeyRef.current) => {
    setLocations((all) => ({ ...all, [key]: { ...(all[key] ?? DEFAULT_LOCATION), ...patch } }));
  }, []);
  const applyLocation = useCallback(
    (location: Record<string, unknown>) => patchLocation({ ...(location as Partial<ModuleLocation>), locationError: "" }),
    [patchLocation],
  );
  const { place, countryPrompt, locationError, hasSelectedLocation, center, mapZoom, viewBounds, bbox, selectedKind, selectedOption, savedMapView } = loc;
  // This page's country (ISO3): the server refuses typed boxes outside it, like a map click.
  const moduleCountry = selectedOption?.country || undefined;
  const setPlace = (value: string) => patchLocation({ place: value });
  const setCountryPrompt = (value: string) => patchLocation({ countryPrompt: value });
  const setLocationError = (value: string) => patchLocation({ locationError: value });
  const setHasSelectedLocation = (value: boolean) => patchLocation({ hasSelectedLocation: value });
  const setBbox = (value: BBox) => patchLocation({ bbox: value });
  const setSavedMapView = (value: ModuleLocation["savedMapView"]) => patchLocation({ savedMapView: value });
  const [locationDataError, setLocationDataError] = useState("");
  const [locationRetry, setLocationRetry] = useState(0);
  const [showGlobe, setShowGlobe] = useState(true);
  const [mapAccessApproved, setMapAccessApproved] = useState(false);
  const [cloud, setCloud] = useState([18]);
  const [resolution, setResolution] = useState("1920");
  const [queryPlan, setQueryPlan] = useState<QueryPlan | null>(null);
  const [question, setQuestion] = useState("Identify the dense built-up area in this region.");
  const [status, setStatus] = useState<"ready" | "searching" | "complete" | "error">("ready");
  // Default to the most recent 90 days (enough for two radar dates and cloud-free optical pictures).
  const [dateFrom, setDateFrom] = useState(() => isoDay(-90));
  const [dateTo, setDateTo] = useState(() => isoDay(0));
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
  // Quick low-detail pictures shown until the Full HD ones arrive (never saved to Reports).
  const [previews, setPreviews] = useState<Partial<Record<ImageSlot, string>>>({});
  const [searchNotice, setSearchNotice] = useState("");
  const imageRun = useRef(new AbortController());
  const imageJobs = useRef<Partial<Record<ImageSlot, () => Promise<void>>>>({});
  // The quick picture comes first; the native 10 m picture (up to 4096 px) is fetched only when
  // someone opens the zoom viewer, so a slow archive never leaves the result without an image.
  const imageRequests = useRef<Partial<Record<ImageSlot, { endpoint: string; body: object }>>>({});
  const hdImages = useRef<Partial<Record<ImageSlot, Promise<string | null>>>>({});
  function loadHdImage(slot: ImageSlot): Promise<string | null> {
    const saved = imageRequests.current[slot];
    if (!saved || isLightServer()) return Promise.resolve(null);
    hdImages.current[slot] ??= apiFetch(`${API_URL}${saved.endpoint}`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...saved.body, native: true }),
      signal: AbortSignal.timeout(600_000),
    }).then(async (response) => {
      if (!response.ok) throw new Error(String(response.status));
      const url = URL.createObjectURL(await response.blob());
      imageUrls.current.add(url);
      return url;
    }).catch(() => { delete hdImages.current[slot]; return null; });
    return hdImages.current[slot]!;
  }
  const imageUrls = useRef(new Set<string>());
  const activeRun = useRef<AbortController | null>(null);
  const [completedAt, setCompletedAt] = useState<string | null>(null);
  const [historyError, setHistoryError] = useState("");
  const [resultQuery, setResultQuery] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState("");
  const [trace, setTrace] = useState<TraceStep[]>([]);
  const [landcoverAnalysis, setLandcoverAnalysis] = useState<LandcoverAnalysis | null>(null);
  // Official ESA WorldCover answer, shown within seconds while our own model still runs.
  const [landcoverReference, setLandcoverReference] = useState<LandcoverAnalysis["reference"]>(null);
  const [placeOptions, setPlaceOptions] = useState<PlaceOption[]>([]);
  // The country list is still on its way (about 2 MB): the search box says so.
  const placesLoading = placeOptions.length === 0 && !locationDataError;
  const [areaCities, setAreaCities] = useState<AreaCity[]>([]);
  const [areaStates, setAreaStates] = useState<AreaState[]>([]);
  const [countryShapes, setCountryShapes] = useState<Record<string, CountryGeometry>>({});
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
  const areaDescription = useMemo(() => describeArea(bbox, areaCities, areaStates, place), [bbox, areaCities, areaStates, place]);
  const infrastructureBefore = infrastructureHistory?.records.find(
    (record) => record.year === new Date(changeAnalysis?.before_scene.datetime ?? "").getUTCFullYear(),
  );
  const infrastructureAfter = infrastructureHistory?.records.find(
    (record) => record.year === new Date(changeAnalysis?.after_scene.datetime ?? "").getUTCFullYear(),
  );
  // Anything not in the built-in list (lakes, farms, villages, any city, or "lat, lon") is looked up
  // worldwide through OpenStreetMap Nominatim by the SatQuery server.
  async function searchWorld(text: string) {
    const key = moduleKeyRef.current; // the answer belongs to the page that asked, even if you move on
    patchLocation({ locationError: "Searching the world map…" }, key);
    try {
      const response = await apiFetch(`${API_URL}/api/places/search?q=${encodeURIComponent(text)}`);
      const payload = (await response.json()) as { places?: unknown[]; detail?: unknown };
      if (!response.ok) throw new Error(apiError(payload, "The world place search did not answer. Try again."));
      const found = (payload?.places ?? [])[0] as
        | { label: string; bbox: BBox; center: [number, number]; trimmed: boolean }
        | undefined;
      if (!found) {
        patchLocation({ locationError: `No place called "${text}" was found. Check the spelling, or type coordinates like 23.03, 72.58.` }, key);
        return;
      }
      if (pathname === "/") approveMapAccess();
      const [west, south, east, north] = found.bbox;
      const span = Math.max(east - west, north - south);
      setShowGlobe(false);
      patchLocation({
        locationError: found.trimmed ? `${found.label} is larger than the 2° (~220 km) processing limit, so a box at its centre is used.` : "",
        place: found.label.split(",").slice(0, 2).join(",").trim(),
        savedMapView: null,
        center: found.center,
        mapZoom: span > 1 ? 8 : span > 0.3 ? 10 : 12,
        viewBounds: found.bbox,
        bbox: found.bbox,
        selectedKind: null,
        selectedOption: null,
        hasSelectedLocation: true,
      }, key);
      setStatus("ready");
    } catch (searchError) {
      patchLocation({ locationError: searchError instanceof Error ? searchError.message : "The world place search did not answer." }, key);
    }
  }
  /** Select a ready-made box (from "Use my location" or a watched place) as the active area. */
  function selectBox(label: string, box: BBox) {
    if (status === "searching") return;
    const [west, south, east, north] = box;
    if (pathname === "/") approveMapAccess();
    setShowGlobe(false);
    patchLocation({
      locationError: "",
      place: label,
      savedMapView: null,
      center: [(south + north) / 2, (west + east) / 2],
      mapZoom: 13,
      viewBounds: box,
      bbox: box,
      selectedKind: null,
      selectedOption: null,
      hasSelectedLocation: true,
    });
    setStatus("ready");
  }
  // Light server: the day the answer on screen was recorded, "" for a live one (kept with its report).
  const answerSaved = useRef("");
  const [readyToRun, setReadyToRun] = useState<{ place: ReadyPlace } | null>(null);
  const [readySize, setReadySize] = useState<{ metres: number } | null>(null);
  /** Choose a ready place's country and square on this page, and the dates or years its result was recorded for. */
  function applyReady(ready: ReadyPlace) {
    const country = placeOptions.find((option) => option.kind === "country" && option.country === ready.iso3) ?? null;
    const box = ready.box;
    const label = box ? `${ready.name}, ${country?.countryName ?? ready.country}` : (country?.countryName ?? ready.country);
    // Pages with their own square keep the country itself; the others get the place, so the map zooms to it.
    const ownSquare = ["/flood", "/flood-risk", "/monsoon", "/farm", "/crop-type"].includes(ready.page);
    const option: PlaceOption | null = !box || ownSquare ? country : country && {
      ...country, label: `${label} — city`, kind: "city", coversWhole: false, zoom: 11,
      center: [(box[1] + box[3]) / 2, (box[0] + box[2]) / 2], bbox: aroundBox(box), viewBounds: aroundBox(box),
    };
    const area = box ?? country?.bbox;
    if (!area) return;
    setShowGlobe(false);
    if (box) setReadySize({ metres: boxSide(box) });
    patchLocation({
      locationError: "",
      place: label,
      countryPrompt: country ? country.label.replace(/ — country$/, "") : "",
      savedMapView: null,
      center: [(area[1] + area[3]) / 2, (area[0] + area[2]) / 2],
      mapZoom: 11,
      viewBounds: box ? aroundBox(box) : (country?.viewBounds ?? null),
      bbox: ownSquare && country ? country.bbox : area,
      selectedKind: option?.kind ?? null,
      selectedOption: option,
      hasSelectedLocation: true,
    });
    if (ready.date_from) setDateFrom(ready.date_from);
    if (ready.date_to) setDateTo(ready.date_to);
    if (ready.before_year) setBeforeYear(String(ready.before_year));
    if (ready.after_year) setAfterYear(String(ready.after_year));
    if (ready.index) setChangeIndex(ready.index);
    setCloud([18]);
  }
  function resolvePlace(label: string, countryOnly = false) {
    if (status === "searching") return false;
    const matches = matchPlaces(placeOptions, label, (option) => !countryOnly || option.kind === "country");
    if (matches.length > 1) {
      setLocationError("Multiple locations match. Choose a full country, state/province, or city label from the list.");
      return false;
    }
    const selected = matches[0];
    if (!selected) {
      if (countryOnly || label.trim().length < 2) {
        setLocationError(countryOnly ? "Type a country name from the list, then click the map or use the state/city list to choose an area." : "Location not found. Choose a matching name from the list.");
        return false;
      }
      void searchWorld(label.trim());
      return false;
    }
    if (pathname === "/") approveMapAccess();
    setShowGlobe(false);
    patchLocation({
      locationError: "",
      place: selected.label.replace(/ — (country|state\/province|city)$/, ""),
      ...(selected.kind === "country" ? { countryPrompt: selected.label.replace(/ — country$/, "") } : {}),
      savedMapView: null,
      center: selected.center,
      mapZoom: selected.zoom,
      viewBounds: selected.viewBounds,
      bbox: selected.bbox,
      selectedKind: selected.kind,
      selectedOption: selected,
      hasSelectedLocation: true,
    });
    setStatus("ready");
    return true;
  }
  useEffect(() => {
    let active = true;
    const load = async (path: string) => {
      const response = await fetch(path, { signal: AbortSignal.timeout(60_000) });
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
              name = fullCountryName(String(p.NAME ?? ""));
            return name && Number.isFinite(lat) && Number.isFinite(lon)
              ? [
                  {
                    label: `${withLocal(name, p.NAME_LOCAL as string | undefined)} — country`,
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
                    label: `${withLocal(name, p.name_local as string | undefined)}, ${country} — city`,
                    center: [lat, lon] as [number, number],
                    bbox: nearbyBBox(lon, lat, 0.065),
                    coversWhole: false,
                    viewBounds: nearbyBBox(lon, lat, 0.12),
                    zoom: 9,
                    kind: "city" as const,
                    country: String(p.adm0_a3 ?? ""),
                    countryName: country,
                    region: String(p.adm1name ?? ""),
                  },
                ]
              : [];
          },
        );
        const cityCounts = new Map<string, number>();
        cityOptions.forEach(option => cityCounts.set(option.label, (cityCounts.get(option.label) ?? 0) + 1));
        const distinctCities = cityOptions.map(option => cityCounts.get(option.label)! > 1
          ? // Two cities of the same name in one country: tell them apart by their state or province, never by coordinates.
            { ...option, label: option.label.replace(`, ${option.countryName} — city`, ` (${option.region || "another one"}), ${option.countryName} — city`) }
          : option).map(({ region: _region, ...option }) => option);
        setPlaceOptions([...countryOptions, ...stateOptions, ...distinctCities]);
        const shapes: Record<string, CountryGeometry> = {};
        for (const feature of (countries as { features: GazetteerFeature[] }).features) {
          const code = String(feature.properties.ADM0_A3 ?? "");
          const geometry = feature.geometry as CountryGeometry | undefined;
          if (code && geometry && (geometry.type === "Polygon" || geometry.type === "MultiPolygon")) shapes[code] = geometry;
        }
        setCountryShapes(shapes);
        setAreaStates((states as { features: AreaState[] }).features);
        setAreaCities((cities as { features: GazetteerFeature[] }).features.flatMap((feature) => {
          const p = feature.properties;
          const lat = Number(p.latitude), lon = Number(p.longitude);
          return Number.isFinite(lat) && Number.isFinite(lon) && p.name
            ? [{ name: String(p.name), admin1: String(p.adm1name ?? ""), country: String(p.adm0name ?? ""), lat, lon, local: p.name_local ? String(p.name_local) : undefined, population: Number(p.pop_max) || undefined }]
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

  const imageData = useRef(new Map<string, Promise<string>>());
  function loadPreview(slot: ImageSlot, endpoint: string, body: object) {
    const controller = imageRun.current;
    void fetchPreview(endpoint, body, controller.signal).then(url => {
      if (!url) return;
      if (controller.signal.aborted) { URL.revokeObjectURL(url); return; }
      imageUrls.current.add(url);
      setPreviews(current => ({ ...current, [slot]: url }));
    });
  }
  // Pictures still on their way for this run: the pop-up waits for them (whole output, not half).
  const [imagesLoading, setImagesLoading] = useState(0);
  function loadImage(slot: ImageSlot, label: string, endpoint: string, body: object) {
    imageRequests.current[slot] = { endpoint, body };
    delete hdImages.current[slot];
    const controller = imageRun.current;
    const runId = reportId.current;
    const job = async () => {
      if (controller.signal.aborted) return;
      setImageErrors(errors => ({ ...errors, [slot]: undefined }));
      setImagesLoading(n => n + 1);
      try {
        // Not cancelled when a new run starts: a late image still completes this run's report.
        const response = await apiFetch(`${API_URL}${endpoint}`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          // The server may wait up to 150 s for Copernicus to build a large picture.
          signal: AbortSignal.timeout(600_000),
        });
        if (!response.ok) throw new Error(`Image could not be loaded (${response.status})`);
        const source = imageProvenance(response);
        const blob = await response.blob();
        if (controller.signal.aborted) {
          const built = runId ? builtReports.current.get(runId) : undefined;
          const name = built?.slotNames[slot];
          if (runId && built && name && !built.input.images[name]) {
            const temporary = URL.createObjectURL(blob);
            built.input.images[name] = await toDataUrl(temporary).finally(() => URL.revokeObjectURL(temporary));
            await saveReport(runId, built.input).catch(() => undefined);
          }
          return;
        }
        const url = URL.createObjectURL(blob);
        imageUrls.current.add(url);
        // Keep a saveable copy now: the blob: URL is revoked when the next run starts,
        // possibly while this run's report is still being saved.
        imageData.current.set(url, blobToDataUrl(blob));
        for (const old of [...imageData.current.keys()].slice(0, -12)) imageData.current.delete(old);
        setImageSources(sources => ({ ...sources, [label]: source }));
        setImages(current => ({ ...current, [slot]: url }));
      } catch (cause) {
        if (!controller.signal.aborted) setImageErrors(errors => ({ ...errors,
          [slot]: cause instanceof Error ? cause.message : "Image unavailable",
        }));
      } finally {
        setImagesLoading(n => Math.max(0, n - 1));
      }
    };
    imageJobs.current[slot] = job;
    void job();
  }

  // 10 minutes: the backup satellite provider can need several minutes for Full HD pictures.
  async function request(url: string, init: RequestInit, timeout = 600_000) {
    const controller = activeRun.current;
    try {
      return await apiFetch(url, {
        ...init,
        signal: AbortSignal.any([
          ...(controller ? [controller.signal] : []),
          AbortSignal.timeout(timeout),
        ]),
      });
    } catch (cause) {
      if (controller?.signal.aborted) throw controller.signal.reason;
      if (cause instanceof DOMException && cause.name === "TimeoutError")
        throw new Error("The satellite server took too long to answer. Please try again in a few minutes, or choose a smaller area.");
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
    // Save the previous result right away if its debounced save has not run yet.
    pendingSave.current?.();
    reportId.current = newReportId();
    setCompletedAt(null);
    setHistoryError("");
    const deadline = window.setTimeout(() => controller.abort(new Error("Analysis timed out. Retry with a smaller area or shorter window.")), 660_000);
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
    setPreviews({});
    setImageSources({});
    setResultQuery(null);
    setLandcoverAnalysis(null);
    setLandcoverReference(null);
  }
  async function runSmartQuery() {
    if (status === "searching" || question.trim().length < 3) return;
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
    const started = clock();
    try {
      const response = await request(`${API_URL}/api/ask/route`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question,
          area: hasSelectedLocation ? { bbox, label: place, country: selectedOption?.country ?? "" } : undefined,
        }),
      }, 60_000);
      const payload = (await response.json()) as AskPlan | { detail?: string };
      if (!response.ok) throw new Error(apiError(payload, "Could not understand the question. Try rewording it."));
      const asked = payload as AskPlan;
      const planMs = Math.round(clock() - started);
      const location = askLocation(asked);
      setStatus("ready");
      // Light server: a ready place that answers this question opens with its saved result.
      const ready = isLightServer() ? readyFor(asked, await readyPlaces()) : null;
      if (ready) {
        handOff(`ready:${asked.page}`, { plan: ready, location: null, question, planMs });
        router.push(urlForKey(asked.page));
        return;
      }
      if (isLightServer() && asked.page === "/planet") throw new Error("Comparing many places needs the full version of SatQuery. Ask about one place instead.");
      const oldMode = asked.route as QueryPlan["mode"];
      if (oldMode in ANALYSIS_ROUTES) {
        const plan: QueryPlan = {
          mode: oldMode,
          index: asked.index ?? "ndvi",
          before_year: asked.before_year,
          after_year: asked.after_year,
          model: "question rules",
          privacy: { processed_locally: true, redacted_categories: [] },
        };
        setQueryPlan(plan);
        const destination = ANALYSIS_ROUTES[oldMode];
        // The answer opens on the matching analysis page, which runs it in its OWN workspace.
        handOff(locationKey(destination), { plan, location, question, planMs });
        handOff(`ask:${destination}`, { plan: asked, location: null, question, planMs });
        router.push(urlForKey(destination));
        return;
      }
      handOff(`ask:${asked.page}`, { plan: asked, location, question, planMs });
      router.push(urlForKey(asked.page));
    } catch (cause) {
      setError(failureMessage(cause, "Could not understand the question. Try rewording it."));
      setStatus("error");
    }
  }
  /** The place a question named, as a page location (country, state or city from the built-in lists when known). */
  function askLocation(asked: AskPlan): Partial<ModuleLocation> {
    const p = asked.place;
    if (!p || !p.from_question) return { ...loc, locationError: "" };
    const plain = (label: string) => englishOnly(label.replace(/ — (country|state\/province|city)$/, "").split(",")[0]).trim().toLocaleLowerCase();
    const countryOption =
      placeOptions.find((o) => o.kind === "country" && o.country === p.country) ??
      placeOptions.find((o) => o.kind === "country" && p.country_name && englishOnly(o.countryName).toLocaleLowerCase() === p.country_name.toLocaleLowerCase()) ??
      null;
    const name = p.name.toLocaleLowerCase();
    const known =
      p.kind === "country"
        ? countryOption
        : (placeOptions.find((o) => o.kind !== "country" && o.country === p.country && plain(o.label) === englishOnly(name).trim()) ?? null);
    const [lat, lon] = p.center;
    const shortLabel = p.kind === "country" || !p.country_name || p.country_name === p.name ? p.name : `${p.name}, ${p.country_name}`;
    const smallBox = (metres: number) => {
      const dLat = metres / 2 / 110_574;
      const dLon = metres / 2 / (111_320 * Math.max(0.1, Math.cos((lat * Math.PI) / 180)));
      const r = (v: number) => Number(v.toFixed(5));
      return [r(lon - dLon), r(lat - dLat), r(lon + dLon), r(lat + dLat)] as BBox;
    };
    const wholePlace = asked.route === "night_lights" || asked.route === "city_report";
    const option: PlaceOption | null = wholePlace
      ? (known ?? {
          label: shortLabel,
          center: p.center,
          bbox: p.bbox,
          viewBounds: p.bbox,
          zoom: 10,
          kind: p.kind === "state" ? "state" : "city",
          country: p.country,
          countryName: countryOption?.countryName ?? p.country_name,
          coversWhole: false,
        })
      : countryOption;
    const box = wholePlace ? (option?.bbox ?? p.bbox) : smallBox(10_000);
    return {
      locationError: "",
      place: wholePlace && option ? option.label.replace(/ — (country|state\/province|city)$/, "") : shortLabel,
      countryPrompt: countryOption ? countryOption.label.replace(/ — country$/, "") : "",
      savedMapView: null,
      center: p.center,
      mapZoom: wholePlace ? (option?.zoom ?? 10) : 11,
      viewBounds: wholePlace ? (option?.viewBounds ?? p.bbox) : box,
      bbox: box,
      selectedKind: option?.kind ?? null,
      selectedOption: option,
      hasSelectedLocation: true,
    };
  }
  // AI Query sent a plan to this page: take the place and question first, run on the next render.
  const [planToRun, setPlanToRun] = useState<{ plan: QueryPlan; planMs: number } | null>(null);
  const statusRef = useRef(status);
  useEffect(() => { statusRef.current = status; }, [status]);
  useEffect(() => {
    const check = () => {
      if (!hasHandoff(moduleKey) || statusRef.current === "searching") return;
      const h = takeHandoff(moduleKey);
      if (!h) return;
      patchLocation(h.location as Partial<ModuleLocation>, moduleKey);
      setQuestion(h.question);
      setPlanToRun({ plan: h.plan as QueryPlan, planMs: h.planMs });
    };
    queueMicrotask(check);
    return subscribeHandoffs(() => queueMicrotask(check));
  }, [moduleKey, patchLocation]);
  // The run functions change every render; the effect below reads the newest ones from this ref.
  const runPlanRef = useRef<(plan: QueryPlan, planMs: number) => void>(() => undefined);
  const ranPlan = useRef<object | null>(null);
  useEffect(() => {
    if (!planToRun || ranPlan.current === planToRun) return;
    ranPlan.current = planToRun;
    // Wait until every effect of this render has run, so runPlanRef holds the run function that
    // already sees the place AI Query handed over (not the default area).
    const job = planToRun;
    queueMicrotask(() => runPlanRef.current(job.plan, job.planMs));
  }, [planToRun]);
  /** Missing or reversed dates: say so and stop, before anything is sent. */
  function stopFor(problem: string) {
    if (!problem) return false;
    setError(problem);
    setStatus("error");
    return true;
  }
  // The API accepts at most a 366-day window; keep the most recent part of a longer range.
  function observationWindow() {
    const start = new Date(`${dateTo}T00:00:00Z`);
    start.setUTCDate(start.getUTCDate() - 366);
    const clampedFrom = start.toISOString().slice(0, 10);
    const clamped = dateFrom < clampedFrom;
    setSearchNotice(clamped ? `One search can cover up to a year, so the latest part was used: ${clampedFrom} to ${dateTo}.` : "");
    return { date_from: clamped ? clampedFrom : dateFrom, date_to: dateTo };
  }
  async function runAnalysis(analysisIndex?: QueryPlan["index"], plan: QueryPlan | null = null, asked = question, questionId?: OpticalQuestionId) {
    if (stopFor(periodProblem(dateFrom, dateTo))) return;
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
      country: moduleCountry,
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
          throw new Error(sceneSearchError(response.status, detail ?? ""));
        }
        return await response.json() as Scene[];
      };
      let scenes = await search();
      if (!scenes.length && searchBody.max_cloud_cover < 50) {
        searchBody.max_cloud_cover = 50;
        setSearchNotice("No clear picture at first, so pictures with up to 50% cloud were searched too.");
        scenes = await search();
      }
      if (!scenes.length) {
        const from = new Date(`${dateFrom}T00:00:00Z`);
        const to = new Date(`${dateTo}T00:00:00Z`);
        from.setUTCDate(from.getUTCDate() - 30);
        to.setUTCDate(to.getUTCDate() + 30);
        searchBody.date_from = from.toISOString().slice(0, 10);
        searchBody.date_to = new Date(Math.min(to.getTime(), Date.now())).toISOString().slice(0, 10);
        setSearchNotice(`No picture in these dates, so up to 30 days before and after were searched too (up to ${searchBody.max_cloud_cover}% cloud).`);
        scenes = await search();
      }
      if (!scenes.length) {
        const [w, so, e, n] = bbox;
        const land = Object.keys(countryShapes).length === 0 || [[(w + e) / 2, (so + n) / 2], [w, so], [w, n], [e, so], [e, n]].some(([x, y]) => findCountry(x, y, countryShapes));
        throw new Error(land ? "No clear satellite picture was found for this area, even after allowing more clouds and a wider date range. Try another area or period." : OPEN_SEA_MESSAGE);
      }
      const selected = scenes[0];
      loadPreview("image", "/api/satellite/image", { ...searchBody, scene_id: selected.id });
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
          question: asked,
          analysis_index: analysisIndex,
          question_id: questionId,
        }),
      });
      answerSaved.current = savedOn(analysisResponse);
      const analysisPayload = (await analysisResponse.json()) as
        | SpectralAnalysis
        | { detail?: string };
      if (!analysisResponse.ok)
        throw new Error(apiError(analysisPayload, "The analysis could not be completed."));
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
        question: asked,
        date_from: searchBody.date_from,
        date_to: searchBody.date_to,
        max_cloud_cover: searchBody.max_cloud_cover,
        resolution: Number(resolution),
        analysis_index: verified.statistics.index,
        question_id: verified.question_id,
      });
      setCompletedAt(new Date().toISOString());
      setStatus("complete");
      const imageBody = { ...searchBody, width: Number(resolution), height: Number(resolution), scene_id: selected.id };
      loadImage("image", "Natural-colour", "/api/satellite/image", imageBody);
      // Every optical question has a highlight map layer (NDVI, NDWI, NDBI, NDMI, MNDWI, BSI).
      if (isHighlightIndex(verified.statistics.index))
        loadImage("evidence", `${INDEX_LABELS[verified.statistics.index]} highlight`, "/api/satellite/image", { ...imageBody, render: verified.statistics.index });
    } catch (cause) {
      setError(failureMessage(cause, "Satellite request failed"));
      setStatus("error");
    }
  }

  async function runChangeAnalysis(before = beforeYear, after = afterYear, index = changeIndex, plan: QueryPlan | null = null) {
    if (stopFor(yearsProblem(before, after))) return;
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
      country: moduleCountry,
      before_from: `${before}-01-01`,
      before_to: yearEnd(before),
      after_from: `${after}-01-01`,
      after_to: yearEnd(after),
      max_cloud_cover: cloud[0],
      index,
      threshold: 0.12,
      width: Number(resolution) || 1920,
      height: Number(resolution) || 1920,
    };
    for (const period of ["before", "after"] as const)
      loadPreview(period, "/api/satellite/image", {
        west: bbox[0], south: bbox[1], east: bbox[2], north: bbox[3], country: moduleCountry,
        date_from: period === "before" ? requestBody.before_from : requestBody.after_from,
        date_to: period === "before" ? requestBody.before_to : requestBody.after_to,
        max_cloud_cover: cloud[0],
      });
    try {
      const analysisStarted = performance.now();
      const response = await request(`${API_URL}/api/analysis/change`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestBody),
      });
      answerSaved.current = savedOn(response);
      const payload = (await response.json()) as ChangeAnalysis | { detail?: string };
      if (!response.ok) throw new Error(apiError(payload, "The comparison could not be completed. Please try again."));
      const result = payload as ChangeAnalysis;
      const comparisonStep: TraceStep = {
        name: `${index.toUpperCase()} bi-temporal change`,
        duration_ms: Math.round(performance.now() - analysisStarted),
        status: "complete",
      };
      setChangeAnalysis(result);
      setScene(result.after_scene);
      const asked = plan ? question : `How did ${INDEX_LABELS[index].toLowerCase()} change between ${before} and ${after}?`;
      setResultQuery({ bbox, analysis_mode: "change", question: asked, ...requestBody, render_resolution: Number(resolution) });
      setTrace([comparisonStep]);
      setCompletedAt(new Date().toISOString());
      setStatus("complete");
      for (const period of ["before", "after"] as const) {
        const periodBody = {
          west: bbox[0], south: bbox[1], east: bbox[2], north: bbox[3], country: moduleCountry,
          date_from: period === "before" ? requestBody.before_from : requestBody.after_from,
          date_to: period === "before" ? requestBody.before_to : requestBody.after_to,
          max_cloud_cover: cloud[0], width: Number(resolution), height: Number(resolution),
          scene_id: result[`${period}_scene`].id,
        };
        const label = period === "before" ? "Before" : "After";
        loadImage(period, label, "/api/satellite/image", periodBody);
        // Signal-specific evidence so the change view differs by selected index.
        loadImage(`${period}Evidence`, `${label} ${INDEX_LABELS[index].toLowerCase()} highlight`, "/api/satellite/image", { ...periodBody, render: index });
      }
      const historyController = imageRun.current;
      void apiFetch(`${API_URL}/api/infrastructure/history`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          west: bbox[0],
          south: bbox[1],
          east: bbox[2],
          north: bbox[3],
      country: moduleCountry,
          year_from: Number(before),
          year_to: Number(after),
        }),
        // The free (keyless) OpenStreetMap history route takes 20-60 s on the public Overpass server.
        signal: AbortSignal.any([historyController.signal, AbortSignal.timeout(90_000)]),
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
      setError(failureMessage(cause, "The comparison could not be completed. Please try again."));
      setStatus("error");
    }
  }
  async function runSarAnalysis(analysisIndex?: QueryPlan["index"], plan: QueryPlan | null = null, asked = question, questionId?: SarQuestionId) {
    if (stopFor(periodProblem(dateFrom, dateTo))) return;
    // Ships and oil questions are asked at sea: the server would refuse a square off the country's land.
    const atSea = questionId !== undefined && SAR_SEA.includes(questionId);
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
      country: atSea ? undefined : moduleCountry,
      ...observationWindow(),
      max_cloud_cover: cloud[0],
      width: Number(resolution) || 1920,
      height: Number(resolution) || 1920,
      question: asked,
      analysis_index: analysisIndex,
      question_id: questionId,
    };
    loadPreview("image", "/api/satellite/sar-image", { ...requestBody, question: undefined, analysis_index: undefined, question_id: undefined });
    try {
      const analysisStarted = performance.now();
      const response = await request(`${API_URL}/api/analysis/sar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestBody),
      });
      answerSaved.current = savedOn(response);
      const payload = (await response.json()) as SarAnalysis | { detail?: string };
      if (!response.ok) throw new Error(apiError(payload, "The radar check could not be completed. Please try again."));
      const result = payload as SarAnalysis;
      setTrace([{ name: "Sentinel-1 terrain-corrected SAR analysis", duration_ms: Math.round(performance.now() - analysisStarted), status: "complete" }]);
      setSarAnalysis(result);
      setScene(result.scene);
      setResultQuery({
        bbox,
        analysis_mode: "sar",
        ...requestBody,
        question_id: result.question_id,
        render_resolution: Number(resolution),
      });
      setCompletedAt(new Date().toISOString());
      setStatus("complete");
      if (result.map_png) setImages(current => ({ ...current, evidence: result.map_png ?? undefined }));
      loadImage("image", "Radar", "/api/satellite/sar-image", { ...requestBody, scene_id: result.scene.id });
    } catch (cause) {
      setError(failureMessage(cause, "The radar check could not be completed. Please try again."));
      setStatus("error");
    }
  }

  async function runLandcover(plan: QueryPlan | null = null) {
    if (stopFor(periodProblem(dateFrom, dateTo))) return;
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
    const requestBody = {
      west: bbox[0],
      south: bbox[1],
      east: bbox[2],
      north: bbox[3],
      country: moduleCountry,
      ...observationWindow(),
      max_cloud_cover: cloud[0],
      width: 1920,
      height: 1920,
    };
    const started = performance.now();
    setLandcoverReference(null);
    loadPreview("image", "/api/satellite/image", requestBody);
    if (!isLightServer()) {
      void request(`${API_URL}/api/analysis/landcover/reference`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestBody),
      })
        .then(async (reply) => (reply.ok ? setLandcoverReference((await reply.json()) as NonNullable<LandcoverAnalysis["reference"]>) : undefined))
        .catch(() => undefined); // optional: the full answer below still includes it when it can
    }
    try {
      const response = await request(
        `${API_URL}/api/analysis/landcover`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(requestBody),
        },
      );
      answerSaved.current = savedOn(response);
      const payload = (await response.json()) as LandcoverAnalysis & {
        detail?: unknown;
      };
      if (!response.ok) throw new Error(apiError(payload, "The land types could not be estimated. Please try again."));
      setLandcoverAnalysis(payload);
      setScene(payload.scene);
      setImageSources(payload.provenance ? { Satellite: payload.provenance } : {});
      setImages({ image: payload.preview_png, evidence: payload.mask_png });
      setResultQuery({
        bbox,
        analysis_mode: "landcover",
        source: "sentinel-2",
        question: plan ? question : "What land cover is in this area?",
        ...requestBody,
      });
      setTrace([
        {
          name: "Local DeepLabV3+ land-cover segmentation",
          duration_ms: Math.round(performance.now() - started),
          status: "complete",
        },
      ]);
      setCompletedAt(new Date().toISOString());
      setStatus("complete");
    } catch (cause) {
      const message = failureMessage(cause, "The land types could not be estimated. Please try again.");
      setError(message);
      setStatus("error");
    }
  }
  // Save each completed run to Reports; re-save (same id) as late images arrive.
  const reportId = useRef<string | null>(null);
  const lastSlotNames = useRef<Partial<Record<ImageSlot, string>>>({});
  const builtReports = useRef(new Map<string, { input: ReportInput; slotNames: Partial<Record<ImageSlot, string>> }>());
  const [reportSaveError, setReportSaveError] = useState("");
  const buildReportRef = useRef<() => Promise<ReportInput | null>>(async () => null);

  const pendingSave = useRef<(() => void) | null>(null);
  useEffect(() => {
    if (status !== "complete" || !completedAt || !resultQuery || !reportId.current) return;
    const id = reportId.current;
    const save = () => {
      pendingSave.current = null;
      buildReportRef.current()
        .then((report) => {
          if (!report) return;
          builtReports.current.set(id, { input: report, slotNames: lastSlotNames.current });
          for (const old of [...builtReports.current.keys()].slice(0, -5)) builtReports.current.delete(old);
          return saveReport(id, report);
        })
        .then(() => setReportSaveError(""))
        .catch((cause) => setReportSaveError(cause instanceof Error ? cause.message : "This result could not be saved to Reports."));
    };
    pendingSave.current = save;
    const timer = window.setTimeout(save, 300);
    return () => window.clearTimeout(timer);
  }, [status, completedAt, resultQuery, images, analysis, changeAnalysis, sarAnalysis, landcoverAnalysis, infrastructureHistory]);
  /** Light server: every saved report says whether it is a saved result or a coarser live one. */
  function withOrigin(details: string[], module: string, saved = "") {
    const line = saved ? savedLine(saved) : coarserLine(module);
    return line ? [line, ...details] : details;
  }
  /** Save a result from one of the extra panels (scene question, joint check). */
  async function saveExtraReport(input: Pick<ReportInput, "module" | "question" | "answer"> & Partial<Omit<ReportInput, "images">> & { box?: BBox; saved?: string; sizeNote?: string; images?: Record<string, string | null | undefined> }) {
    const { box, sizeNote, saved, ...rest } = input;
    const described = describeArea(box ?? bbox, areaCities, areaStates, box ? "" : place);
    const named = box ? "" : place;
    await saveReport(
      newReportId(),
      await buildModuleReport(
        {
          area: reportArea(named, described.near ? described.label : selectedOption?.countryName || described.label, sizeNote ?? described.size),
          credits: [COPERNICUS("Sentinel-2", ""), NATURAL_EARTH],
          ...rest,
          details: withOrigin(rest.details ?? [], rest.module, saved),
        },
        fullHdPicture,
      ),
    );
  }
  async function buildReport(): Promise<ReportInput | null> {
    if (!resultQuery) return null;
    const text = (value: unknown) => (typeof value === "string" ? value : "");
    const mode = text(resultQuery.analysis_mode);
    const box = Array.isArray(resultQuery.bbox) && resultQuery.bbox.length === 4 ? (resultQuery.bbox as BBox) : null;
    const described = box ? describeArea(box, areaCities, areaStates, place) : null;
    const area = described
      ? reportArea(place, described.near ? described.label : selectedOption?.countryName || described.label, described.size)
      : place || "Selected area";
    const year = (value?: string) => (value ? value.slice(0, 4) : "");
    const page = MODULE_NAMES[mode] ?? "Analysis";
    const moduleName = page;
    const slotNames: Partial<Record<ImageSlot, string>> = {};
    let answer = "", details: string[] = [], limitations: string[] = [], credits: string[] = [], charts: ReportChart[] = [];
    if (analysis) {
      const label = analysis.statistics.target_label || INDEX_LABELS[analysis.statistics.index];
      answer = analysis.answer;
      details = [`Satellite image date: ${analysis.scene.datetime.slice(0, 10)} · cloud ${analysis.scene.cloud_cover.toFixed(1)}%`, `Data quality ${(analysis.confidence * 100).toFixed(0)}% · clear pixels ${(analysis.statistics.valid_fraction * 100).toFixed(1)}%`];
      limitations = plainLimitations(analysis.limitations);
      credits = [COPERNICUS("Sentinel-2", year(analysis.scene.datetime), analysis.provenance?.provider_label)];
      charts = [
        { title: `${label} coverage`, unit: "%", bars: [{ label, value: round(analysis.statistics.target_fraction * 100) }, { label: "Other", value: round((1 - analysis.statistics.target_fraction) * 100) }] },
        { title: `${label} index values`, unit: "", bars: [{ label: "Low (10%)", value: analysis.statistics.p10 }, { label: "Middle", value: analysis.statistics.median }, { label: "High (90%)", value: analysis.statistics.p90 }] },
      ];
      // The map layer belongs to the index (e.g. all vegetation for NDVI), not to the question's threshold.
      Object.assign(slotNames, isHighlightIndex(analysis.statistics.index) ? { image: "Natural colour", evidence: `${INDEX_LABELS[analysis.statistics.index]} highlight` } : { image: "Natural colour" });
    } else if (changeAnalysis) {
      const label = INDEX_LABELS[changeAnalysis.index];
      const before = year(changeAnalysis.before_scene.datetime), after = year(changeAnalysis.after_scene.datetime);
      answer = changeAnalysis.answer;
      details = [`Compared ${before} with ${after} · data quality ${(changeAnalysis.confidence * 100).toFixed(0)}%`];
      limitations = plainLimitations(changeAnalysis.limitations);
      credits = [COPERNICUS("Sentinel-2", `${before}, ${after}`, changeAnalysis.after_provenance?.provider_label), ...(infrastructureHistory ? [OSM] : [])];
      charts = [
        { title: "Changed area", unit: " km²", bars: [{ label: "Gain", value: round(changeAnalysis.estimated_gain_km2) }, { label: "Loss", value: round(changeAnalysis.estimated_loss_km2) }] },
        changeAnalysis.index === "ndbi"
          ? { title: "Built-up share of the area", unit: "%", bars: [{ label: before, value: round(changeAnalysis.mean_before * 100) }, { label: after, value: round(changeAnalysis.mean_after * 100) }] }
          : { title: `Average ${label.toLowerCase()} index`, unit: "", bars: [{ label: before, value: changeAnalysis.mean_before }, { label: after, value: changeAnalysis.mean_after }] },
      ];
      Object.assign(slotNames, { before: `Before (${changeAnalysis.before_scene.datetime.slice(0, 10)})`, after: `After (${changeAnalysis.after_scene.datetime.slice(0, 10)})`, beforeEvidence: `${label} highlight ${before}`, afterEvidence: `${label} highlight ${after}` });
    } else if (sarAnalysis) {
      const stats = sarAnalysis.statistics;
      answer = sarAnalysis.answer;
      details = [
        sarAnalysis.before_scene
          ? `Radar dates compared: ${sarAnalysis.before_scene.datetime.slice(0, 10)} → ${sarAnalysis.scene.datetime.slice(0, 10)} · valid pixels ${(stats.valid_fraction * 100).toFixed(1)}%`
          : `Radar image date: ${sarAnalysis.scene.datetime.slice(0, 10)} · clear pixels ${(stats.valid_fraction * 100).toFixed(1)}%`,
      ];
      limitations = plainLimitations(sarAnalysis.limitations);
      credits = [COPERNICUS("Sentinel-1", year(sarAnalysis.scene.datetime), sarAnalysis.provenance?.provider_label)];
      charts = [...(stats.target_label && stats.target_fraction != null ? [{ title: stats.target_label, unit: "%", bars: [
        { label: stats.target_label, value: round(stats.target_fraction * 100) },
        { label: "Other", value: round((1 - stats.target_fraction) * 100) },
      ] }] : []), { title: "Radar surface types", unit: "%", bars: [
        { label: "Very dark (calm water, smooth ground)", value: round(stats.low_backscatter_fraction * 100) },
        { label: "Bright (rough)", value: round(stats.strong_backscatter_fraction * 100) },
        { label: "In between", value: round(Math.max(0, 1 - stats.low_backscatter_fraction - stats.strong_backscatter_fraction) * 100) },
      ] }];
      Object.assign(slotNames, sarAnalysis.map_png ? { image: "Radar image", evidence: "Radar findings" } : { image: "Radar image" });
    } else if (landcoverAnalysis) {
      answer = landcoverAnalysis.answer;
      limitations = plainLimitations(landcoverAnalysis.limitations);
      credits = [COPERNICUS("Sentinel-2", year(landcoverAnalysis.scene?.datetime), landcoverAnalysis.provenance?.provider_label)];
      charts = [{ title: "Land-cover share", unit: "%", bars: landcoverAnalysis.classes.map((item) => ({ label: item.name || item.label.replace(/_/g, " "), value: round(item.fraction * 100) })) }];
      const ref = landcoverAnalysis.reference;
      if (ref) {
        credits.push(`Official map: ${ref.source}.`);
        charts.unshift({ title: `Official ESA WorldCover ${ref.year} share`, unit: "%", bars: ref.classes.map((item) => ({ label: item.name, value: round(item.fraction * 100) })) });
        if (ref.note) limitations = [ref.note, ...limitations];
      }
      Object.assign(slotNames, { image: "Source image", evidence: "Land-cover classes" });
    } else return null;
    credits.push(NATURAL_EARTH);
    details = withOrigin(details, moduleName, answerSaved.current);
    lastSlotNames.current = slotNames;
    const pictures: Record<string, string> = {};
    for (const [slot, name] of Object.entries(slotNames) as Array<[ImageSlot, string]>) {
      const source = images[slot];
      if (source) pictures[name] = await (imageData.current.get(source) ?? toDataUrl(source));
    }
    return {
      kind: "workspace",
      module: moduleName,
      question: text(resultQuery.question).slice(0, 500) || moduleName,
      area,
      answer,
      details,
      limitations,
      credits,
      charts,
      images: pictures,
      data: { query: resultQuery, scene, completed_at: completedAt, analysis, change: changeAnalysis, sar: sarAnalysis ? { ...sarAnalysis, map_png: undefined } : null, landcover: landcoverAnalysis ? { ...landcoverAnalysis, preview_png: undefined, mask_png: undefined, reference: landcoverAnalysis.reference ? { ...landcoverAnalysis.reference, map_png: undefined } : null } : null, history: infrastructureHistory },
    };
  }
  const notifiedRun = useRef<string | null>(null);
  useEffect(() => {
    if (pathname === "/query") return;
    const runId = reportId.current;
    if (!runId || notifiedRun.current === runId) return;
    if (status === "complete" && imagesLoading === 0) {
      notifiedRun.current = runId;
      notifyOutput(pathname, true);
    } else if (status === "error") {
      notifiedRun.current = runId;
      notifyOutput(pathname, false, error);
    }
  }, [status, imagesLoading, error, pathname]);
  useEffect(() => { runPlanRef.current = (plan: QueryPlan, planMs: number) => {
    const planStep: TraceStep = { name: `Local LLM plan · ${plan.model}`, duration_ms: planMs, status: "complete" };
    // Same start step as a button click: new report id, one run at a time, time limit.
    void execute(async () => {
      if (plan.mode === "change") {
        const before = String(plan.before_year ?? Number(beforeYear));
        const after = String(plan.after_year ?? Number(afterYear));
        setBeforeYear(before);
        setAfterYear(after);
        setChangeIndex(plan.index);
        await runChangeAnalysis(before, after, plan.index, plan);
      } else if (plan.mode === "landcover") {
        await runLandcover(plan);
      } else if (plan.mode === "sar") {
        // Free wording: the radar tool decides from the words and refuses what it cannot measure.
        await runSarAnalysis(undefined, plan);
      } else {
        if (plan.index === "ndvi" || plan.index === "ndwi" || plan.index === "ndbi")
          setChangeIndex(plan.index);
        await runAnalysis(plan.index, plan);
      }
      setTrace((steps) => [planStep, ...steps]);
    });
  }; });

  useEffect(() => { buildReportRef.current = buildReport; });
  // A ready place was picked: run its question once the place and dates above are on screen.
  const runReadyRef = useRef<(ready: ReadyPlace) => void>(() => undefined);
  useEffect(() => {
    runReadyRef.current = (ready) =>
      void execute(async () => {
        if (ready.page === "/change") await runChangeAnalysis();
        else if (ready.page === "/landcover") await runLandcover();
        else if (ready.page === "/radar")
          await runSarAnalysis(undefined, null, SAR_QUESTIONS.find((item) => item.id === ready.question)?.label, ready.question as SarQuestionId);
        else await runAnalysis(undefined, null, OPTICAL_QUESTIONS.find((item) => item.id === ready.question)?.label, ready.question as OpticalQuestionId);
      });
  });
  useEffect(() => {
    if (!readyToRun) return;
    queueMicrotask(() => runReadyRef.current(readyToRun.place));
  }, [readyToRun]);
  return {
    place,
    setPlace,
    countryPrompt,
    setCountryPrompt,
    locationError,
    locationDataError,
    retryLocations: () => setLocationRetry(value => value + 1),
    hasSelectedLocation,
    setHasSelectedLocation,
    // A real area (state, city, typed or drawn box), not just a whole country.
    areaReady: isAreaReady({ hasSelectedLocation, selectedKind, bbox, optionBbox: selectedOption?.bbox }),
    // A box the person chose on the map (click, typed corners or drawn): one update, so the page's
    // country stays chosen but the area counts as picked at once.
    pickBox: (box: BBox, label: string) =>
      patchLocation({ bbox: box, hasSelectedLocation: true, selectedKind: null, place: label, locationError: "" }),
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
    reportSaveError,
    saveExtraReport,
    selectedKind,
    selectedOption,
    countryShapes,
    areaStates,
    moduleKey,
    describeBBox: (box: BBox, placeName = "") => describeArea(box, areaCities, areaStates, placeName),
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
    previews,
    searchNotice,
    retryImage: (slot: ImageSlot) => { void imageJobs.current[slot]?.(); },
    loadHdImage,
    imageUrl,
    beforeImageUrl,
    afterImageUrl,
    evidenceImageUrl,
    beforeEvidenceImageUrl,
    afterEvidenceImageUrl,
    resultQuery,
    error,
    trace,
    landcoverAnalysis,
    landcoverReference,
    placeOptions,
    placesLoading,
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
    selectBox,
    applyLocation,
    applyReady,
    /** The side of the ready place just picked, for the "Square size" list. */
    readySize,
    runReady: (ready: ReadyPlace) => setReadyToRun({ place: ready }),
    /** The ready place last picked on this page (light server only). */
    readyPlace: readyToRun?.place ?? null,
    runSmartQuery: () => execute(runSmartQuery),
    runAnalysis: (index?: QueryPlan["index"], asked?: string, questionId?: OpticalQuestionId) => execute(() => runAnalysis(index, null, asked, questionId)),
    runChangeAnalysis: () => execute(() => runChangeAnalysis()),
    runSarAnalysis: (index?: QueryPlan["index"], asked?: string, questionId?: SarQuestionId) => execute(() => runSarAnalysis(index, null, asked, questionId)),
    runLandcover: () => execute(() => runLandcover()),
    cancelRun,
    completedAt,
    historyError,
    infrastructureBefore,
    infrastructureAfter,
    savedMapView,
    setSavedMapView,
  };
}

const WorkspaceContext = createContext<ReturnType<typeof useWorkspaceState> | null>(null);

/** Which page a component belongs to (a kept-alive hidden page is not the open page). */
export const PagePathContext = createContext<string | null>(null);

export function SatQueryProvider({ children, pagePath }: { children: ReactNode; pagePath: string }) {
  const key = locationKey(pagePath);
  const workspace = useWorkspaceState(key);
  useLayoutEffect(() => {
    publishWorkspace(key, workspace);
  });
  useEffect(() => () => dropWorkspace(key), [key]);
  return <WorkspaceContext.Provider value={workspace}>{children}</WorkspaceContext.Provider>;
}

/** The open page's workspace, for the top bar (which sits outside every page). */
export function useOpenPageWorkspace() {
  return useWorkspaceAt<ReturnType<typeof useWorkspaceState>>(pageKey(usePathname()));
}

export function useSatQuery() {
  const workspace = useContext(WorkspaceContext);
  if (!workspace) throw new Error("SatQuery workspace provider is missing");
  return workspace;
}

/** Pop-up helper for panels shared by several pages: names the page the panel sits on. */
export function usePageNotify() {
  const own = useContext(PagePathContext);
  const live = usePathname();
  const path = own ?? pageKey(live);
  return useCallback((ok = true, detail = "") => notifyOutput(path, ok, detail), [path]);
}
