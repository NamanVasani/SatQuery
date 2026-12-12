"use client";
import { notifyOutput } from "@/components/module-jobs";
import { useCallback, useEffect, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { AlertTriangle, Waves } from "lucide-react";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import MapRow, { CoordinateInputs, SelectedAreaSummary } from "@/components/map-row";
import { useSatQuery } from "@/components/satquery-provider";

const FloodRiskMap = dynamic(() => import("@/components/flood-risk-map"), {
  ssr: false,
  loading: () => <div className="map-loading">Loading map…</div>,
});

type Box = [number, number, number, number];
type Region = { id: string; name: string; bbox: Box; flood_events_used: number | null; roc_auc: number | null };
type Model = {
  model: string;
  test: string;
  roc_auc: number;
  pr_auc: number;
  recall_high: number;
  precision_high: number;
  baseline_roc_auc: number;
  baseline_pr_auc: number;
  flooded_share: number;
  held_out_regions?: Array<{ id: string; name: string; roc_auc: number; baseline_roc_auc: number }>;
};
type Reason = { feature: string; label: string; direction: "raises" | "lowers"; area_value: string; region_value: string; effect: number };
type AreaResult = {
  region_name: string;
  bounds: Box;
  cells: number;
  cell_km: number;
  level: "low" | "medium" | "high";
  share_high: number;
  share_medium: number;
  share_low: number;
  mean_probability: number;
  past_flooded_share: number;
  overlay_png: string;
  reasons: Reason[];
  thresholds: { medium: number; high: number };
  model: Model;
  caveats: string[];
};

// A well-known flood-prone place in each region, used as the first area.
const START: Record<string, [number, number]> = {
  assam: [94.2, 26.95],
  bihar: [85.9, 26.1],
  kerala: [76.4, 9.4],
  gujarat: [73.0, 21.7],
  east_up: [83.0, 26.7],
  west_bengal: [88.2, 22.6],
  odisha: [86.2, 20.4],
};
const SIZES = [0.25, 0.5, 1, 2];
const pct = (value: number) => `${(value * 100).toFixed(value < 0.1 ? 1 : 0)}%`;

function boxAround(lon: number, lat: number, size: number, region: Box): Box {
  const half = size / 2;
  const cx = Math.min(Math.max(lon, region[0] + half), region[2] - half);
  const cy = Math.min(Math.max(lat, region[1] + half), region[3] - half);
  return [cx - half, cy - half, cx + half, cy + half].map((v) => Math.round(v * 1000) / 1000) as Box;
}

export default function FloodRisk() {
  const { saveExtraReport } = useSatQuery();
  const saveReportRef = useRef(saveExtraReport);
  useEffect(() => {
    saveReportRef.current = saveExtraReport;
  });
  const [regions, setRegions] = useState<Region[]>([]);
  const [model, setModel] = useState<Model | null>(null);
  const [regionId, setRegionId] = useState("assam");
  const [size, setSize] = useState(0.5);
  const [area, setArea] = useState<Box | null>(null);
  const [result, setResult] = useState<AreaResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const region = regions.find((item) => item.id === regionId);

  const run = useCallback(async (box: Box, save = true) => {
    setBusy(true);
    setError("");
    try {
      const response = await apiFetch(`${API_URL}/api/flood-risk/area`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bbox: box }),
      });
      const body: unknown = await response.json();
      if (!response.ok) throw new Error(apiError(body, "Could not work out the flood risk for this area."));
      const risk = body as AreaResult;
      setResult(risk); notifyOutput("/flood-risk");
      // The sample shown when the page opens is not saved; only areas the person picks go to Reports.
      if (save) void saveReportRef.current({
        module: "Flood risk",
        box,
        area: `Part of ${risk.region_name}, India, centred ${((box[1] + box[3]) / 2).toFixed(2)}°N, ${((box[0] + box[2]) / 2).toFixed(2)}°E`,
        question: `How likely is this part of ${risk.region_name} to flood?`,
        answer: `Flood risk is ${risk.level}: ${Math.round(risk.share_high * 100)}% of the area is high risk, ${Math.round(risk.share_medium * 100)}% medium.`,
        details: risk.reasons.map((r) => `${r.label} ${r.direction} the risk (${r.area_value} here vs ${r.region_value} in the region).`),
        limitations: risk.caveats,
        credits: [],
        images: { "Flood risk map": risk.overlay_png },
      }).catch(() => setError("The result is shown, but it could not be saved to Reports."));
    } catch (err) {
      setResult(null);
      setError((err as Error).message); notifyOutput("/flood-risk", false, err instanceof Error ? err.message : "");;
    } finally {
      setBusy(false);
    }
  }, []);

  const startRegion = useCallback(
    (next: Region, boxSize: number, save = true) => {
      const [lon, lat] = START[next.id] ?? [(next.bbox[0] + next.bbox[2]) / 2, (next.bbox[1] + next.bbox[3]) / 2];
      const box = boxAround(lon, lat, boxSize, next.bbox);
      setArea(box);
      void run(box, save);
    },
    [run],
  );

  useEffect(() => {
    apiFetch(`${API_URL}/api/flood-risk/regions`)
      .then(async (response) => {
        const body: unknown = await response.json();
        if (!response.ok) throw new Error(apiError(body, "Could not load the flood-risk regions."));
        const data = body as { regions: Region[]; model: Model };
        setRegions(data.regions);
        setModel(data.model);
        const first = data.regions.find((item) => item.id === "assam") ?? data.regions[0];
        if (first) startRegion(first, 0.5, false);
      })
      .catch((err: Error) => setError(err.message));
  }, [startRegion]);

  const pick = (lon: number, lat: number, newSize = size) => {
    if (!region) return;
    const box = boxAround(lon, lat, newSize, region.bbox);
    setArea(box);
    void run(box);
  };

  const [coordProblem, setCoordProblem] = useState("");
  const typedPoint = (lon: number, lat: number) => {
    if (!region) return;
    const [w, so, e, n] = region.bbox;
    if (lon < w || lon > e || lat < so || lat > n) {
      setCoordProblem(`That point is outside the ${region.name} model region. Type a point inside the dashed region.`);
      return;
    }
    setCoordProblem("");
    pick(lon, lat);
  };

  return (
    <section className="module-page flood-page">
      <header className="page-heading">
        <p>Prediction model · India sample regions</p>
        <h1>Flood risk</h1>
        <span>Will this area flood in a heavy monsoon? A machine-learning model trained on 2000–2018 satellite flood maps shows how likely each 1 km cell is to flood, and why.</span>
      </header>

      <div className="flood-warning" role="note">
        <AlertTriangle size={22} aria-hidden />
        <p>
          <b>Statistical risk from past floods, not a forecast.</b> Not for insurance, legal, property or evacuation decisions. For warnings follow IMD, CWC and your state disaster authority.
        </p>
      </div>

      <div className="flood-layout">
        <MapRow
          label="Pick an area"
          side={
            <div className="map-row-controls flood-controls">
          <h2><Waves size={22} aria-hidden /> Pick an area</h2>
          <label className="flood-field">
            Region
            <select value={regionId} onChange={(event) => {
                const next = regions.find((item) => item.id === event.target.value);
                setRegionId(event.target.value);
                if (next) startRegion(next, size);
              }} disabled={!regions.length}>
              {regions.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
          <label className="flood-field">
            Area size
            <select
              value={size}
              onChange={(event) => {
                const next = Number(event.target.value);
                setSize(next);
                if (area) pick((area[0] + area[2]) / 2, (area[1] + area[3]) / 2, next);
              }}
            >
              {SIZES.map((value) => (
                <option key={value} value={value}>
                  About {Math.round(value * 111)} × {Math.round(value * 111)} km
                </option>
              ))}
            </select>
          </label>
          <CoordinateInputs
            box={area}
            disabled={busy || !region}
            onProblem={setCoordProblem}
            onCentre={typedPoint}
            onBox={(box) => typedPoint((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)}
          />
          <p className="box-step-hint">Click inside the dashed region on the map. Typed corners use their centre (fixed area sizes).</p>
          <SelectedAreaSummary box={area} />
          {coordProblem && <p className="api-error" role="alert">{coordProblem}</p>}
          <ul className="flood-legend" aria-label="Map colours">
            <li><i className="flood-swatch high" /> High risk (≥ {pct(result?.thresholds.high ?? 0.5)} chance)</li>
            <li><i className="flood-swatch medium" /> Medium ({pct(result?.thresholds.medium ?? 0.2)}–{pct(result?.thresholds.high ?? 0.5)})</li>
            <li><i className="flood-swatch low" /> Low (below {pct(result?.thresholds.medium ?? 0.2)})</li>
          </ul>
            </div>
          }
          map={
        <div className="flood-map-wrap map-row-mapbox">
          {region && area ? (
            <FloodRiskMap region={region.bbox} area={area} overlay={result ? { url: result.overlay_png, bounds: result.bounds } : null} onPick={pick} />
          ) : (
            <div className="map-loading">{error ? "Map unavailable" : "Loading regions…"}</div>
          )}
          {busy && <div className="flood-busy">Working out the risk…</div>}
        </div>
          }
        />

      <div className="layout-a-result">
      {error && (
        <p className="api-error" role="alert">
          {error}
        </p>
      )}

      {!result && (
        <section className="module-card">
          <h2>Result</h2>
          <div className="module-empty">
            <p>{busy ? "Working out the risk…" : "Your result will appear here."}</p>
            <span>Pick a region, then click inside the dashed region on the map.</span>
          </div>
        </section>
      )}
      {result && (
        <div className="flood-results">
          <section className={`module-card flood-answer ${result.level}`}>
            <h2>
              {result.level === "high" ? "High" : result.level === "medium" ? "Medium" : "Low"} flood risk in a heavy monsoon
            </h2>
            <div className="flood-stats">
              <div><b>{pct(result.share_high)}</b><span>of land is high risk</span></div>
              <div><b>{pct(result.share_medium)}</b><span>medium risk</span></div>
              <div><b>{pct(result.mean_probability)}</b><span>average chance per cell</span></div>
              <div><b>{pct(result.past_flooded_share)}</b><span>was seen flooded in 2000–2018</span></div>
            </div>
            <p className="module-note">
              {result.cells.toLocaleString()} land cells of about {result.cell_km} km in {result.region_name}. Rivers, lakes and sea are left out.
            </p>
          </section>

          <section className="module-card flood-reasons">
            <h2>Top reasons</h2>
            <ol>
              {result.reasons.map((reason) => (
                <li key={reason.feature}>
                  <b>{reason.label}</b>: {reason.area_value} here vs {reason.region_value} across the region.{" "}
                  <span className={reason.direction === "raises" ? "flood-up" : "flood-down"}>{reason.direction === "raises" ? "Raises" : "Lowers"} risk</span>
                </li>
              ))}
            </ol>
            <p className="module-note">Reasons are SHAP values: how much each input pushed the model up or down in this area, averaged over about 5 km blocks.</p>
          </section>

          <section className="module-card flood-model">
            <h2>How good is the model?</h2>
            {model && (
              <ul>
                <li>Tested on areas it never saw (whole 55 km blocks held out).</li>
                <li>
                  Ranking quality (ROC-AUC): <b>{model.roc_auc.toFixed(2)}</b> vs <b>{model.baseline_roc_auc.toFixed(2)}</b> for a simple “low ground near a river” rule.
                </li>
                <li>
                  Of all cells that really flooded, it marks <b>{pct(model.recall_high)}</b> as high risk; <b>{pct(model.precision_high)}</b> of its high-risk cells really flooded.
                </li>
                {model.held_out_regions && model.held_out_regions.length > 0 && (
                  <li>
                    Harder test, a whole region it never saw (trained on the other {model.held_out_regions.length - 1}):
                    <table className="flood-heldout">
                      <thead>
                        <tr><th scope="col">Region</th><th scope="col">Model</th><th scope="col">Simple rule</th></tr>
                      </thead>
                      <tbody>
                        {model.held_out_regions.map((item) => (
                          <tr key={item.id}>
                            <th scope="row">{item.name}</th>
                            <td><b>{item.roc_auc.toFixed(2)}</b></td>
                            <td>{item.baseline_roc_auc.toFixed(2)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </li>
                )}
              </ul>
            )}
            <h2>Limits</h2>
            <ul>
              {result.caveats.map((caveat) => (
                <li key={caveat}>{caveat}</li>
              ))}
            </ul>
          </section>
        </div>
      )}
      </div>
      </div>
    </section>
  );
}
