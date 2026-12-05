"use client";
// Workspace state shared by every page. Focused concerns live in hooks/:
//   use-place-catalog   gazetteer loading       use-result-images  rendered images
//   use-report-history  saved runs              use-map-access     map consent
//   use-analysis-run    cancellation/timeouts
// This file keeps the location selection and the analysis workflows.
import { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { describeArea } from "@/lib/area-description";
import { ANALYSIS_ROUTES } from "@/lib/modules";
import { namedPlaces } from "@/lib/question-place";
import { useAnalysisRun } from "@/hooks/use-analysis-run";
import { useMapAccess } from "@/hooks/use-map-access";
import { usePlaceCatalog } from "@/hooks/use-place-catalog";
import { downloadJson, useReportHistory } from "@/hooks/use-report-history";
import { useResultImages } from "@/hooks/use-result-images";
import {
  API_URL,
  apiError,
  type BBox,
  type ChangeAnalysis,
  type ImageSlot,
  type InfrastructureHistory,
  type LandcoverAnalysis,
  type PlaceOption,
  type ProcessingProvenance,
  type QueryPlan,
  type SarAnalysis,
  type Scene,
  type SpectralAnalysis,
  type TraceStep,
} from "@/lib/satquery/types";

export { API_URL };

function useWorkspaceState() {
  const router = useRouter();
  const pathname = usePathname();
  const { placeOptions, areaCities, areaStates, locationDataError, retryLocations } = usePlaceCatalog();
  const mapAccess = useMapAccess();
  const { approveMapAccess } = mapAccess;
  const {
    images, setImages, imageErrors, setImageErrors, imageSources, setImageSources,
    loadImage, clearImages, resetRun, currentSignal, retryImage,
  } = useResultImages();
  const reportHistory = useReportHistory();
  const { getReport } = reportHistory;

  const [savedMapView, setSavedMapView] = useState<{ center: [number, number]; zoom: number } | null>(null);
  const [place, setPlace] = useState("");
  const [countryPrompt, setCountryPrompt] = useState("");
  const [locationError, setLocationError] = useState("");
  const [reportExporting, setReportExporting] = useState(false);
  const [reportExportError, setReportExportError] = useState("");
  const exportLock = useRef(false);
  const [hasSelectedLocation, setHasSelectedLocation] = useState(false);
  const [showGlobe, setShowGlobe] = useState(true);
  const [center, setCenter] = useState<[number, number]>([20, 0]);
  const [mapZoom, setMapZoom] = useState(2);
  const [viewBounds, setViewBounds] = useState<BBox | null>(null);
  const [bbox, setBbox] = useState<BBox>([78.4, 22.4, 79.6, 23.6]);
  const [selectedKind, setSelectedKind] = useState<PlaceOption["kind"] | null>(null);
  const [selectedOption, setSelectedOption] = useState<PlaceOption | null>(null);

  // Observation settings
  const [cloud, setCloud] = useState([18]);
  const [resolution, setResolution] = useState("512");
  const [dateFrom, setDateFrom] = useState("2025-01-01");
  const [dateTo, setDateTo] = useState("2025-03-31");
  const [beforeYear, setBeforeYear] = useState("2017");
  const [afterYear, setAfterYear] = useState(String(new Date().getFullYear()));
  const [changeIndex, setChangeIndex] = useState<"ndbi" | "ndvi" | "ndwi">("ndbi");
  const [question, setQuestion] = useState("Identify the dense built-up area in this region.");

  // Run results
  const [queryPlan, setQueryPlan] = useState<QueryPlan | null>(null);
  const [status, setStatus] = useState<"ready" | "searching" | "complete" | "error">("ready");
  const [scene, setScene] = useState<Scene | null>(null);
  const [analysis, setAnalysis] = useState<SpectralAnalysis | null>(null);
  const [changeAnalysis, setChangeAnalysis] = useState<ChangeAnalysis | null>(null);
  const [infrastructureHistory, setInfrastructureHistory] = useState<InfrastructureHistory | null>(null);
  const [sarAnalysis, setSarAnalysis] = useState<SarAnalysis | null>(null);
  const [landcoverAnalysis, setLandcoverAnalysis] = useState<LandcoverAnalysis | null>(null);
  const [searchNotice, setSearchNotice] = useState("");
  const [completedAt, setCompletedAt] = useState<string | null>(null);
  const [historyError, setHistoryError] = useState("");
  const [resultQuery, setResultQuery] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState("");
  const [trace, setTrace] = useState<TraceStep[]>([]);
  const [uploadResult, setUploadResult] = useState("");

  const { request, failureMessage, execute, isRunning, cancelRun, runStartedAt, setRunStartedAt } = useAnalysisRun(
    (message) => {
      setError(message);
      setStatus("error");
    },
    () => setStatus((value) => (value === "searching" ? "error" : value)),
  );
  const run = (work: () => Promise<void>) =>
    execute(work, () => {
      setCompletedAt(null);
      setHistoryError("");
    });

  const {
    image: imageUrl,
    before: beforeImageUrl,
    after: afterImageUrl,
    evidence: evidenceImageUrl,
    beforeEvidence: beforeEvidenceImageUrl,
    afterEvidence: afterEvidenceImageUrl,
  } = images;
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

  function clearResultImages() {
    clearImages();
    setSearchNotice("");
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
        name: plan.model.startsWith("rules") ? `Rule-based plan · ${plan.model}` : `Local LLM plan · ${plan.model}`,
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
      const historySignal = currentSignal();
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
        signal: AbortSignal.any([historySignal, AbortSignal.timeout(15_000)]),
      })
        .then(async (historyResponse) => {
          if (!historyResponse.ok) throw new Error(apiError(await historyResponse.json(), "Mapping history is unavailable for this area or period."));
          const history = (await historyResponse.json()) as InfrastructureHistory;
          if (!historySignal.aborted) setInfrastructureHistory(history);
        })
        .catch((cause) => {
          if (!historySignal.aborted) setHistoryError(cause instanceof Error ? cause.message : "Optional mapping history is unavailable. Satellite change measurements remain usable.");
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

  const buildReportRef = useRef<() => Promise<Record<string, unknown>>>(async () => ({}));
  const saveReportRef = useRef(reportHistory.save);
  useEffect(() => {
    buildReportRef.current = buildReport;
    saveReportRef.current = reportHistory.save;
  });
  // Save each completed run; re-save as late images arrive (same id overwrites).
  useEffect(() => {
    if (status !== "complete" || !completedAt || !resultQuery) return;
    const timer = window.setTimeout(() => {
      void buildReportRef.current().then((report) => saveReportRef.current({
        id: completedAt,
        saved_at: completedAt,
        // Label from the analysed box itself, not the (editable) search text.
        place: Array.isArray(resultQuery.bbox) && resultQuery.bbox.length === 4
          ? describeArea(resultQuery.bbox as BBox, areaCities, areaStates).near || "Selected area"
          : "Uploaded file",
        mode: typeof resultQuery.analysis_mode === "string" ? resultQuery.analysis_mode : "analysis",
        summary: (landcoverAnalysis ?? changeAnalysis ?? sarAnalysis ?? analysis)?.answer ?? "Completed analysis",
        report,
      })).catch(() => undefined);
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [status, completedAt, resultQuery, images, analysis, changeAnalysis, sarAnalysis, landcoverAnalysis, areaCities, areaStates]);
  async function openSavedReport(id: string) {
    const saved = await getReport(id);
    if (!saved || isRunning()) return;
    const report = saved.report as Partial<{
      started_at: string | null; completed_at: string | null; scene: Scene | null;
      query: Record<string, unknown> | null; question_plan: QueryPlan | null; execution_trace: TraceStep[];
      verified_analysis: SpectralAnalysis | null; verified_change_analysis: ChangeAnalysis | null;
      mapped_infrastructure_history: InfrastructureHistory | null; verified_sar_analysis: SarAnalysis | null;
      model_landcover_analysis: LandcoverAnalysis | null; rendered_image_sources: Record<string, ProcessingProvenance>;
      rendered_images: Partial<Record<ImageSlot, string>>; optional_history_error: string | null;
    }>;
    resetRun();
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
      downloadJson(await buildReport(), `satquery-${scene?.id ?? "uploaded-landcover"}.json`);
    } catch (cause) {
      setReportExportError(cause instanceof Error ? cause.message : "Could not export the report. Retry the download.");
    } finally {
      exportLock.current = false;
      setReportExporting(false);
    }
  }
  return {
    ...mapAccess,
    history: reportHistory.history,
    historyStorageError: reportHistory.historyStorageError,
    removeSavedReport: reportHistory.removeSavedReport,
    downloadSavedReport: reportHistory.downloadSavedReport,
    place,
    setPlace,
    countryPrompt,
    setCountryPrompt,
    locationError,
    locationDataError,
    retryLocations,
    reportExporting,
    reportExportError,
    hasSelectedLocation,
    setHasSelectedLocation,
    showGlobe,
    setShowGlobe,
    center,
    mapZoom,
    viewBounds,
    bbox,
    setBbox,
    bboxLabel,
    areaDescription,
    openSavedReport,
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
    retryImage,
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
    queryPlan,
    setQueryPlan,
    resolvePlace,
    runSmartQuery: () => run(runSmartQuery),
    runAnalysis: (index?: QueryPlan["index"]) => run(() => runAnalysis(index)),
    runChangeAnalysis: () => run(() => runChangeAnalysis()),
    runSarAnalysis: (index?: QueryPlan["index"]) => run(() => runSarAnalysis(index)),
    runLandcover: (file?: File) => run(() => runLandcover(file)),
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
