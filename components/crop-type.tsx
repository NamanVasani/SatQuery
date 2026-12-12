"use client";
import MapRow from "@/components/map-row";
import { notifyOutput } from "@/components/module-jobs";
import { useEffect, useMemo, useState } from "react";
import dynamic from "next/dynamic";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { useSatQuery } from "@/components/satquery-provider";
import { boxOutsideCountry } from "@/lib/country-shape";
import { COPERNICUS, NATURAL_EARTH } from "@/lib/reports";
import { phenologyText } from "@/lib/result-summary";

const CropMap = dynamic(() => import("@/components/crop-map"), {
  ssr: false,
  loading: () => <div className="map-loading">Loading map…</div>,
});

type ClassMetric = { precision: number; recall: number; f1: number; support: number; tested?: boolean };
type Scored = { name: string; overall_accuracy: number; macro_f1: number; macro_f1_tested_classes?: number };
type ModelCard = {
  version: string;
  classes: string[];
  class_labels: Record<string, string>;
  latest_season: number;
  typical_curves: Record<string, number[]>;
  curve_days: number[];
  metrics: {
    model: {
      overall_accuracy: number;
      macro_f1: number;
      macro_f1_tested_classes?: number;
      per_class: Record<string, ClassMetric>;
    };
    baseline: Scored;
    previous_model?: Scored;
  };
  tested_classes?: string[];
  min_test_fields_for_tested?: number;
  split?: { test_fields: number; test_blocks: number };
  examples: { name: string; lat: number; lon: number; label: string; season_year: number }[];
  caveats: string[];
};
type Probability = { class: string; label: string; probability: number; tested?: boolean };
type Result = {
  status: "ok" | "insufficient_data" | "not_vegetated";
  message?: string;
  season: string;
  prediction?: string;
  prediction_label?: string;
  confidence?: number;
  low_confidence?: boolean;
  prediction_tested?: boolean;
  probabilities?: Probability[];
  ndvi_curve?: number[];
  curve_days?: number[];
  observations?: { day: number; ndvi: number }[];
  phenology?: { green_up_day: number; peak_day: number; senescence_day: number; peak_ndvi: number };
  scenes: { id: string; date: string; cloud_cover: number; clear_at_point: boolean }[];
  caveats: string[];
  cached: boolean;
};

const COLORS: Record<string, string> = {
  wheat: "#b8860b",
  mustard: "#e6b800",
  sugarcane: "#2f9e44",
  rice: "#1c7ed6",
  maize: "#e8590c",
  other_crop: "#9c36b5",
  fallow: "#868e96",
};
const pct = (v: number) => `${(v * 100).toFixed(1)}%`;
const MIN_TESTED = 10;

function isTested(card: ModelCard, c: string) {
  if (card.tested_classes) return card.tested_classes.includes(c);
  return (card.metrics.model.per_class[c]?.support ?? 0) >= (card.min_test_fields_for_tested ?? MIN_TESTED);
}

function seasonDate(day: number, seasonYear: number) {
  const d = new Date(Date.UTC(seasonYear - 1, 10, 1 + day));
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
}

export default function CropType({ embedded = false }: { embedded?: boolean }) {
  const { saveExtraReport, countryShapes } = useSatQuery();
  const [card, setCard] = useState<ModelCard | null>(null);
  const [cardError, setCardError] = useState("");
  const [lat, setLat] = useState<number | null>(null);
  const [lon, setLon] = useState<number | null>(null);
  // Default to the latest complete season (set when the model card arrives), not the training season.
  const [season, setSeason] = useState<number>(2022);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [resultSeason, setResultSeason] = useState(2022);

  useEffect(() => {
    apiFetch(`${API_URL}/api/crop-type/model`)
      .then(async (response) => {
        const body = await response.json().catch(() => null);
        if (!response.ok) throw new Error(apiError(body, "The crop-type model is not available."));
        setCard(body as ModelCard);
        if ((body as ModelCard).latest_season) setSeason((body as ModelCard).latest_season);
      })
      .catch((err: Error) => setCardError(err.message));
  }, []);

  const seasons = useMemo(() => {
    const last = card?.latest_season ?? 2026;
    return Array.from({ length: last - 2018 }, (_, i) => last - i);
  }, [card]);

  async function classify(event?: { preventDefault: () => void }) {
    event?.preventDefault();
    if (lat === null || lon === null) {
      setError("Click the map or type a latitude and longitude first.");
      return;
    }
    // The model is for Indian farmland: typed numbers get the same country check as a map click.
    const outside = boxOutsideCountry([lon, lat, lon, lat], countryShapes.IND, "India (भारत)");
    if (outside) {
      setError(outside);
      return;
    }
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const response = await apiFetch(`${API_URL}/api/crop-type/classify`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lat, lon, season_year: season }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiError(body, "Crop-type prediction failed."));
      const crop = body as Result;
      setResult(crop); notifyOutput("/crop-type");
      setResultSeason(season);
      const d = 0.0015;
      void saveExtraReport({
        module: "Crop type",
        box: [lon - d, lat - d, lon + d, lat + d],
        question: `Which crop grows at ${lat.toFixed(4)}, ${lon.toFixed(4)} in the ${crop.season} season?`,
        answer:
          crop.status === "ok"
            ? `Most likely ${crop.prediction_label ?? crop.prediction} (${Math.round((crop.confidence ?? 0) * 100)}% confidence).`
            : crop.message ?? "No crop could be predicted for this field.",
        details: (crop.probabilities ?? []).map((p) => `${p.label}: ${Math.round(p.probability * 100)}%`),
        limitations: crop.caveats,
        credits: [COPERNICUS("Sentinel-2", ""), NATURAL_EARTH],
      }).catch(() => setError("The result is shown, but it could not be saved to Reports."));
    } catch (err) {
      setError((err as Error).message); notifyOutput("/crop-type", false, err instanceof Error ? err.message : "");;
    } finally {
      setBusy(false);
    }
  }

  const chartData = useMemo(() => {
    if (!card) return [];
    const days = result?.curve_days ?? card.curve_days;
    return days.map((day, i) => {
      const row: Record<string, number | string> = { day: seasonDate(day, resultSeason) };
      for (const c of card.classes) row[c] = card.typical_curves[c]?.[i];
      if (result?.ndvi_curve) row.this_field = result.ndvi_curve[i];
      return row;
    });
  }, [card, result, resultSeason]);

  return (
    <div className={embedded ? "crop-model-tab" : "module-page crop-page"}>
      <header className="page-heading">
        <p>Own model · Sentinel-2 time series</p>
        <h1>Crop type</h1>
        <span>
          Pick a field in India. We read every clear Sentinel-2 image of that spot over one rabi (winter) season,
          build its greenness curve and let our own trained model say which crop it looks like.
        </span>
      </header>

      {cardError && <p className="crop-error" role="alert">{cardError}</p>}

      <div className="crop-layout">
        <MapRow
          label="Choose your field"
          side={
            <div className="map-row-controls crop-point-controls">
            <label className="module-field">
              Latitude
              <input type="number" step="any" value={lat ?? ""} onChange={(e) => setLat(e.target.value === "" ? null : Number(e.target.value))} required />
            </label>
            <label className="module-field">
              Longitude
              <input type="number" step="any" value={lon ?? ""} onChange={(e) => setLon(e.target.value === "" ? null : Number(e.target.value))} required />
            </label>
              <p className="selected-area-summary">This model reads one point (your field), so there is no box size or corners to draw: click the map or type the latitude and longitude.</p>
          {card && card.examples.length > 0 && (
            <div className="crop-examples">
              <b>Try a labelled test field</b> (never seen in training):
              <div>
                {card.examples.map((ex) => (
                  <button
                    key={ex.name}
                    type="button"
                    onClick={() => {
                      setLat(ex.lat);
                      setLon(ex.lon);
                      setSeason(ex.season_year);
                    }}
                  >
                    {ex.name}
                  </button>
                ))}
              </div>
            </div>
          )}
            </div>
          }
          map={
            <div className="map-row-mapbox">
          <CropMap
            lat={lat}
            lon={lon}
            onPick={(a, b) => {
              setLat(Number(a.toFixed(5)));
              setLon(Number(b.toFixed(5)));
            }}
          />
            </div>
          }
        />
        <section className="module-card crop-picker">
          <form onSubmit={classify} className="crop-form">
            <label className="module-field">
              Rabi season
              <select value={season} onChange={(e) => setSeason(Number(e.target.value))} aria-label="Rabi season">
                {seasons.map((y) => (
                  <option key={y} value={y}>
                    {y - 1}-{String(y).slice(2)}
                    {y === 2022 ? " (training season)" : ""}
                  </option>
                ))}
              </select>
            </label>
            <button className="run-button" type="submit" disabled={busy || !card}>
              {busy ? "Reading Sentinel-2 images… (up to a minute)" : "Predict crop"}
            </button>
          </form>
          {error && <p className="crop-error" role="alert">{error}</p>}
        </section>

        <section className="module-card crop-result" aria-live="polite">
          {!result && !busy && <p>Pick a field and press “Predict crop”. The answer and its curve appear here.</p>}
          {busy && <p>Searching Earth Search for the season&apos;s images and reading the pixels at your point…</p>}
          {(result?.status === "insufficient_data" || result?.status === "not_vegetated") && (
            <>
              <h2>{result.status === "not_vegetated" ? "No crop found here" : "No prediction"}</h2>
              <p>{result.message}</p>
            </>
          )}
          {result?.status === "ok" && card && (
            <>
              <p className="crop-season">{result.season}</p>
              <h2>
                {result.prediction_label} <span className="crop-confidence">{pct(result.confidence ?? 0)} confidence</span>
              </h2>
              {result.low_confidence && (
                <p className="crop-warning">Low confidence: the model is unsure. Treat this as a guess.</p>
              )}
              {result.prediction_tested === false && (
                <p className="crop-warning">
                  Not tested: too few fields of this crop in the held-out test areas to measure how often this answer
                  is right. Do not rely on it.
                </p>
              )}
              <ul className="crop-probs">
                {result.probabilities?.map((p) => (
                  <li key={p.class}>
                    <span>
                      {card.class_labels[p.class] ?? p.label}
                      {p.tested === false && <em className="crop-untested"> (not tested)</em>}
                    </span>
                    <span className="crop-bar">
                      <i style={{ width: pct(p.probability), background: COLORS[p.class] }} />
                    </span>
                    <b>{pct(p.probability)}</b>
                  </li>
                ))}
              </ul>
              {result.phenology && (
                <p>
                  {phenologyText(
                    seasonDate(result.phenology.green_up_day, resultSeason),
                    seasonDate(result.phenology.peak_day, resultSeason),
                    seasonDate(result.phenology.senescence_day, resultSeason),
                    result.phenology.green_up_day,
                    result.phenology.peak_day,
                  )}{" "}
                  Peak greenness (NDVI) {result.phenology.peak_ndvi.toFixed(2)}. Clear dates used:{" "}
                  {result.observations?.length} of {result.scenes.length} scenes{result.cached ? " (cached result)" : ""}.
                </p>
              )}
            </>
          )}
        </section>
      </div>

      {card && (
        <section className="module-card crop-chart">
          <h2>Greenness (NDVI) curve vs typical curves per crop</h2>
          <p>Typical curves are the median of the training fields of each crop (2021-22 season).</p>
          <div className="crop-chart-box">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={{ top: 10, right: 20, bottom: 10, left: 0 }}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="day" tick={{ fontSize: 16 }} />
                <YAxis domain={[0, 1]} tick={{ fontSize: 16 }} />
                <Tooltip contentStyle={{ fontSize: 16 }} formatter={(v) => (typeof v === "number" ? v.toFixed(2) : v)} />
                <Legend wrapperStyle={{ fontSize: 16 }} />
                {card.classes.map((c) => (
                  <Line key={c} type="monotone" dataKey={c} name={c.replace("_", " ")} stroke={COLORS[c]} strokeWidth={1.5} strokeDasharray="5 4" dot={false} />
                ))}
                {result?.ndvi_curve && (
                  <Line type="monotone" dataKey="this_field" name="this field" stroke="#d9480f" strokeWidth={4} dot />
                )}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </section>
      )}

      {card && (
        <section className="module-card crop-card">
          <h2>How good is the model? (measured on held-out areas)</h2>
          <p>
            Model version {card.version}. All rows below are scored on the same{" "}
            {card.split ? `${card.split.test_fields} test fields in ${card.split.test_blocks} map areas` : "test fields"}{" "}
            that no model trained on.
          </p>
          <table className="crop-table">
            <thead>
              <tr><th>Model</th><th>Overall accuracy</th><th>Macro F1 (all classes)</th></tr>
            </thead>
            <tbody>
              <tr>
                <td><b>This model (v{card.version})</b></td>
                <td><b>{pct(card.metrics.model.overall_accuracy)}</b></td>
                <td><b>{card.metrics.model.macro_f1.toFixed(2)}</b></td>
              </tr>
              {card.metrics.previous_model && (
                <tr>
                  <td>Previous {card.metrics.previous_model.name}</td>
                  <td>{pct(card.metrics.previous_model.overall_accuracy)}</td>
                  <td>{card.metrics.previous_model.macro_f1.toFixed(2)}</td>
                </tr>
              )}
              <tr>
                <td>Baseline: {card.metrics.baseline.name}</td>
                <td>{pct(card.metrics.baseline.overall_accuracy)}</td>
                <td>{card.metrics.baseline.macro_f1.toFixed(2)}</td>
              </tr>
            </tbody>
          </table>
          <h3>Per crop</h3>
          <table className="crop-table">
            <thead>
              <tr><th>Crop</th><th>Precision</th><th>Recall</th><th>F1</th><th>Test fields</th></tr>
            </thead>
            <tbody>
              {card.classes.map((c) => {
                const m = card.metrics.model.per_class[c];
                return (
                  <tr key={c}>
                    <td>{card.class_labels[c]}</td>
                    {!isTested(card, c) ? (
                      <td colSpan={3}>
                        Not tested ({m.support === 0 ? "no" : "too few"} fields of this crop in the held-out areas)
                      </td>
                    ) : (
                      <>
                        <td>{pct(m.precision)}</td>
                        <td>{pct(m.recall)}</td>
                        <td>{m.f1.toFixed(2)}</td>
                      </>
                    )}
                    <td>{m.support}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <h3>Honest caveats</h3>
          <ul className="crop-caveats">
            {card.caveats.map((c) => <li key={c}>{c}</li>)}
          </ul>
        </section>
      )}
    </div>
  );
}
