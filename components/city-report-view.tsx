"use client";
import { askForArea } from "@/lib/area-guard";
import { PreviewPicture, useQuickPreview } from "@/components/preview-picture";
import { notifyOutput } from "@/components/module-jobs";
import { useEffect, useState, useRef } from "react";
import Link from "next/link";
import { AskedNote, useAskHandoff } from "@/components/ask-handoff";
import PlacePicker from "@/components/place-picker";
import RunProgress from "@/components/run-progress";
import AccuracyNote from "@/components/accuracy-note";
import { useSatQuery } from "@/components/satquery-provider";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { NATURAL_EARTH } from "@/lib/reports";
import BeforeAfterSlider from "@/components/before-after-slider";
import { cityChangeTone } from "@/lib/result-summary";
import styles from "./insights.module.css";

type Metrics = {
  greenery_pct: number;
  summer_heat_c: number | null;
  clear_pct: number;
  built_pct?: number | null;
  trees_pct?: number | null;
  water_pct?: number | null;
  farmland_pct?: number | null;
  built_km2?: number | null;
};
type Scene = { scene: string; date: string; platform: string; season: string; pictures?: number; dates?: string[]; picture?: string };
type CityReport = {
  city: string;
  bbox?: number[];
  year_a: number;
  year_b: number;
  area_km2?: number;
  metrics: { a: Metrics; b: Metrics; change: Record<string, number | null> };
  land?: { year_a: number; year_b: number } | null;
  land_note?: string | null;
  night_lights: { change_pct: number | null; source?: string; note?: string; year_a?: number; year_b?: number };
  flood?: {
    level?: string;
    level_label?: string;
    high_share?: number;
    headline?: string;
    meaning?: string;
    note?: string;
    river?: { level?: string; level_label?: string; headline?: string };
    rain?: { level?: string; level_label?: string; usual_wettest_day_mm?: number; record_day_mm?: number; record_year?: number };
  };
  score: number | null;
  grade: string | null;
  score_formula: string;
  score_explained?: string;
  meaning?: string;
  notes: string[];
  weather_swing?: boolean;
  scenes: { a: Scene; b: Scene };
  images: { a: string; b: string };
  method: string;
  caveats: string[];
  credits: string[];
};

// Landsat pictures go back to 1985; the current year is offered too (its summer may already be over).
const LAST = new Date().getFullYear();
const YEARS = Array.from({ length: LAST - 1985 + 1 }, (_, i) => LAST - i);
const signed = (v: number | null | undefined, unit: string) => (v === null || v === undefined ? "n/a" : `${v > 0 ? "+" : ""}${v || 0}${unit}`);
/** The score is mostly about built-up land, trees and water: without the land map it would mean little. */
const scoreOf = (report: CityReport) =>
  report.score !== null && report.metrics.a.built_pct != null && report.metrics.b.built_pct != null ? { score: report.score, grade: report.grade ?? "" } : null;
const NO_SCORE = "No score this time: the yearly land map (built-up land, trees, water, farmland) was not available for this place and these years, and most of the score comes from it.";
const STEP_LABELS: [string, string][] = [
  ["landmap", "Read the yearly 10 m land map (built-up land, trees, water, farmland)"],
  ["lights", "Measure night lights (same as the Night lights page)"],
  ["flood", "Work out flood risk (rivers and heavy rain)"],
  ["year_a", "Merge the clear summer pictures of the earlier year"],
  ["year_b", "Merge the clear summer pictures of the later year"],
  ["done", "Compare the two years and draw the Full HD pictures"],
];
const wait = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

const FAILED = "The city report could not be made. Try again.";
const TOO_LONG = "The city report took too long. Try again in a few minutes.";
/** Hosts that can stop or copy the server between two requests (Vercel) are built with this set to "1". */
const ONE_REQUEST = process.env.NEXT_PUBLIC_ONE_REQUEST_REPORT === "1";
type JobState = { status: string; done?: string[]; error?: string; report?: CityReport };
type Runner = (body: string, onSteps: (done: string[]) => void) => Promise<CityReport>;
const post = (path: string, body: string) => apiFetch(`${API_URL}${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body });

const pollReport: Runner = async (body, onSteps) => {
  const started = await post("/api/cityreport/start", body);
  const job = (await started.json().catch(() => null)) as { job: string } | null;
  if (!started.ok || !job) throw new Error(apiError(job, FAILED));
  for (let tries = 0; tries < 900; tries++) {
    await wait(1000);
    const response = await apiFetch(`${API_URL}/api/cityreport/job/${job.job}`);
    const state = (await response.json().catch(() => null)) as JobState | null;
    if (!response.ok || !state) throw new Error(apiError(state, FAILED));
    onSteps(state.done ?? []);
    if (state.status === "error") throw new Error(state.error || FAILED);
    if (state.status === "done" && state.report) return state.report;
  }
  throw new Error(TOO_LONG);
};

const streamReport: Runner = async (body, onSteps) => {
  const response = await post("/api/cityreport/stream", body);
  if (!response.ok || !response.body) throw new Error(apiError(await response.json().catch(() => null), FAILED));
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let text = "";
  for (;;) {
    const { done, value } = await reader.read();
    text += done ? decoder.decode() : decoder.decode(value, { stream: true });
    const lines = text.split("\n");
    text = lines.pop() ?? "";
    for (const line of lines) {
      const state = JSON.parse(line) as JobState;
      onSteps(state.done ?? []);
      if (state.status === "error") throw new Error(state.error || FAILED);
      if (state.status === "done" && state.report) return state.report;
    }
    if (done) throw new Error(TOO_LONG);
  }
};

export default function CityReportView() {
  const { bbox, place, areaReady, saveExtraReport, selectedOption } = useSatQuery();
  const [yearA, setYearA] = useState(2018);
  const [yearB, setYearB] = useState(2023);
  const [busy, setBusy] = useState<"" | "build" | "pdf">("");
  const [done, setDone] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [report, setReport] = useState<CityReport | null>(null);
  const quick = useQuickPreview();
  const [autoRun, setAutoRun] = useState(0);
  const asked = useAskHandoff("/city-report", (a) => {
    if (a.plan.before_year) setYearA(a.plan.before_year);
    if (a.plan.after_year) setYearB(Math.min(a.plan.after_year, LAST));
    setAutoRun((n) => n + 1);
  });
  const city = place.replace(/ — (city|state\/province)$/, "");
  const sameYears = yearA === yearB;
  const body = () => JSON.stringify({ bbox, city, country: selectedOption?.country || undefined, year_a: yearA, year_b: yearB });

  const build = async () => {
    if (!areaReady) return askForArea();
    if (sameYears) return setError("Pick two different years.");
    setBusy("build");
    setError("");
    setDone([]);
    setReport(null); // never show the last city's numbers under the new inputs
    // Sentinel-2 pictures exist from 2017: a quick look at the later year while the report is made.
    const later = Math.max(yearA, yearB);
    if (later >= 2017 && bbox) {
      const today = new Date().toISOString().slice(0, 10);
      const end = `${later}-12-31` < today ? `${later}-12-31` : today;
      quick.start("/api/satellite/image", { west: bbox[0], south: bbox[1], east: bbox[2], north: bbox[3], country: selectedOption?.country || undefined, date_from: `${later}-01-01`, date_to: end, max_cloud_cover: 20 });
    }
    try {
      const made = await (ONE_REQUEST ? streamReport : pollReport)(body(), setDone);
      setReport(made);
      notifyOutput("/city-report");
      void saveExtraReport({
        module: "City report",
        question: `How did ${made.city} change from ${made.year_a} to ${made.year_b}?`,
        answer: scoreOf(made) ? `City score ${made.score}/100, grade ${made.grade}. ${made.meaning ?? ""}`.trim() : NO_SCORE,
        details: made.land_note ? [made.land_note, ...made.notes] : made.notes,
        limitations: made.caveats,
        credits: [...made.credits, NATURAL_EARTH],
        images: { [`Before ${made.year_a}`]: made.images.a, [`After ${made.year_b}`]: made.images.b },
      }).catch(() => setError("The result is shown, but it could not be saved to Reports."));
    } catch (err) {
      setError(err instanceof Error ? err.message : "The city report could not be made.");
      notifyOutput("/city-report", false, err instanceof Error ? err.message : "");
    } finally {
      setBusy("");
      quick.clear();
    }
  };

  const pdf = async () => {
    if (!report) return;
    setBusy("pdf");
    setError("");
    try {
      // The PDF is made from the report on screen (its own place and years), not from changed inputs.
      const response = await apiFetch(`${API_URL}/api/cityreport/pdf`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bbox: report.bbox ?? bbox, city: report.city, country: selectedOption?.country || undefined, year_a: report.year_a, year_b: report.year_b }),
      });
      if (!response.ok) throw new Error(apiError(await response.json().catch(() => null), "The PDF could not be made."));
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `city-report-${(report.city || "city").normalize("NFKD").replace(/[^A-Za-z0-9]+/g, "-").replace(/^-|-$/g, "")}-${report.year_a}-${report.year_b}.pdf`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The PDF could not be made.");
    } finally {
      setBusy("");
    }
  };

  // Ask SatQuery handed over a city and years: build the report once they are on screen.
  const autoRunFn = useRef(build);
  useEffect(() => {
    autoRunFn.current = build;
  });
  const autoDone = useRef(0);
  useEffect(() => {
    if (!autoRun || !areaReady || autoDone.current === autoRun) return;
    autoDone.current = autoRun;
    void autoRunFn.current();
  }, [autoRun, areaReady]);

  return (
    <section className={`module-page ${styles.page}`}>
      <header className="page-heading">
        <p>City report</p>
        <h1>City report card</h1>
        <span>
          Pick any city in the world and two years. You get how much land was built on, trees, water, farmland, green
          plants, summer ground heat, night lights and flood risk (rivers and heavy rain), a score out of 100 and a PDF. All from free
          satellite data (NASA, the US Geological Survey and a yearly 10 m land map).
        </span>
      </header>
      <AskedNote asked={asked} />
      <div className="layout-a-grid">
      <PlacePicker map />
      <div className={`${styles.card} layout-a-controls layout-a-run`}>
        <h2>Years</h2>
        <div className={styles.row}>
          <label className={styles.field}>
            Earlier year
            <select value={yearA} onChange={(e) => setYearA(Number(e.target.value))} disabled={!!busy}>
              {YEARS.map((y) => <option key={y}>{y}</option>)}
            </select>
          </label>
          <label className={styles.field}>
            Later year
            <select value={yearB} onChange={(e) => setYearB(Number(e.target.value))} disabled={!!busy}>
              {YEARS.map((y) => <option key={y}>{y}</option>)}
            </select>
          </label>
          <button className={styles.button} type="button" onClick={build} disabled={!!busy || sameYears}>
            {busy === "build" ? "Making the report…" : "Make report card"}
          </button>
          {report && (
            <button className={styles.secondary} type="button" onClick={pdf} disabled={!!busy}>
              {busy === "pdf" ? "Preparing PDF…" : "Download PDF"}
            </button>
          )}
        </div>
        {sameYears && <p className={styles.error} role="alert">Pick two different years.</p>}
        {!busy && (
          <p className={styles.note}>
            The area must be city-sized (under about 65 km across). Built-up land, trees, water and farmland can be compared
            for 2017–2023; pictures, green plants and heat for any year from 1985. Usually 30–60 seconds the first time;
            the same city and years again is instant.
          </p>
        )}
        {busy === "build" && (
          <RunProgress mode="city" sizeWord="for a city this size" steps={STEP_LABELS.map(([key, label]) => ({ label, done: done.includes(key) }))} />
        )}
        {error && <p className={styles.error} role="alert">{error}</p>}
      </div>
      <div className="layout-a-result">
        {report ? (
          <CityResult report={report} />
        ) : (
          <div className={styles.card}>
            <h2>Result</h2>
            <div className="module-empty"><p>{busy === "build" ? "Making the report…" : "Your result will appear here."}</p><span>Choose a city and two years, then press “Make report card”.</span>{busy === "build" && quick.src && <PreviewPicture src={quick.src} alt={`${city} in ${Math.max(yearA, yearB)}`} label={`${city} in ${Math.max(yearA, yearB)}`} />}</div>
          </div>
        )}
      </div>
      </div>
    </section>
  );
}

type Row = { label: string; key: keyof Metrics; delta: "greenery_pp" | "trees_pp" | "built_pp" | "water_pp" | "farmland_pp" | "heat_c"; unit: string; hint: string; landMap?: boolean };
const METRIC_ROWS: Row[] = [
  { label: "Built-up land", key: "built_pct", delta: "built_pp", unit: "%", hint: "buildings, roads and paved ground", landMap: true },
  { label: "Trees", key: "trees_pct", delta: "trees_pp", unit: "%", hint: "tree cover, parks with trees", landMap: true },
  { label: "Water", key: "water_pct", delta: "water_pp", unit: "%", hint: "rivers, lakes, ponds and sea inside the area", landMap: true },
  { label: "Farmland", key: "farmland_pct", delta: "farmland_pp", unit: "%", hint: "fields with crops", landMap: true },
  { label: "Green plants", key: "greenery_pct", delta: "greenery_pp", unit: "%", hint: "anything green in summer: trees, gardens, fields, grass" },
  { label: "Summer ground heat", key: "summer_heat_c", delta: "heat_c", unit: " °C", hint: "how hot the ground and roofs get (not the air)" },
];

const SCORE_EXPLAINED =
  "How the score works: 50 means the city stayed about the same. More trees or water push the score up; losing trees or water, or a lot of new building, push it down. Green plants, summer heat and night lights count only a little, because the weather of one summer moves them. The score always stays between 0 and 100.";
/** "landsat-8" -> "satellite picture (Landsat 8)" (older saved reports carry the raw name). */
function satelliteLabel(platform: string) {
  const name = (platform || "").replace(/[-_]/g, " ").trim().replace(/\b\w/g, (c) => c.toUpperCase());
  return name ? `satellite picture (${name})` : "satellite picture";
}

function gradeTone(score: number) {
  return score >= 70 ? "good" : score >= 45 ? "fair" : "low";
}

const value = (v: number | null | undefined, unit: string) => (v === null || v === undefined ? "n/a" : `${v}${unit}`);
const yearsOf = (report: CityReport, row: Row) => (row.landMap && report.land ? [report.land.year_a, report.land.year_b] : [report.year_a, report.year_b]);

/** Plain-text summary for copying or sharing (only the measured numbers). */
function shareText(report: CityReport) {
  const { a, b, change } = report.metrics;
  const lines = [
    `${report.city} city report card ${report.year_a} → ${report.year_b}: ${scoreOf(report) ? `${report.score}/100 (grade ${report.grade})` : "no score (land map not available)"}`,
    ...METRIC_ROWS.filter((row) => a[row.key] !== null && a[row.key] !== undefined).map((row) => {
      const [ya, yb] = yearsOf(report, row);
      return `${row.label} (${ya} → ${yb}): ${value(a[row.key], row.unit)} → ${value(b[row.key], row.unit)} (${signed(change[row.delta], row.unit === "%" ? " pts" : row.unit)})`;
    }),
    report.night_lights.source === "sample" ? "Night lights: not available (only sample data)" : `Night lights: ${signed(report.night_lights.change_pct, "%")}`,
    report.flood?.level_label ? `${report.flood.rain ? "Flood risk (rivers + heavy rain)" : "River-flood risk"}: ${report.flood.level_label}` : "",
    "Made with SatQuery AI (Landsat, Esri land map, NASA Black Marble).",
  ];
  return lines.filter(Boolean).join("\n");
}

function CityResult({ report }: { report: CityReport }) {
  const { a, b, change } = report.metrics;
  const lights = report.night_lights;
  const flood = report.flood;
  const [shared, setShared] = useState("");
  const scored = scoreOf(report);
  const tone = scored ? gradeTone(scored.score) : "none";
  const rows = METRIC_ROWS.filter((row) => !(row.landMap && (a[row.key] === null || a[row.key] === undefined)));
  const share = async () => {
    const text = shareText(report);
    try {
      if (typeof navigator.share === "function") await navigator.share({ title: `${report.city} city report card`, text });
      else {
        await navigator.clipboard.writeText(text);
        setShared("Summary copied. Paste it into a message or email.");
      }
    } catch {
      setShared("Sharing was cancelled.");
    }
  };
  const pictures = (k: "a" | "b") => {
    const scene = report.scenes[k];
    const n = scene.pictures ?? 1;
    if (scene.picture) return `${report[`year_${k}`]} · picture: ${scene.picture} · numbers: ${(scene.platform || "Landsat").replace(/[-_]/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())}`;
    return `${report[`year_${k}`]} · ${satelliteLabel(scene.platform)} · ${n > 1 ? `${n} clear pictures merged, ${scene.season}` : scene.date}`;
  };
  return (
    <>
      <div className={`${styles.card} ${styles.reportHero}`}>
        <div className={`${styles.scoreRing} ${styles["tone_" + tone]}`} style={{ ["--score" as string]: `${scored ? Math.max(0, Math.min(100, scored.score)) : 0}` }}>
          <b>{scored ? scored.score : "–"}</b>
          <span>{scored ? "of 100" : "no score"}</span>
        </div>
        <div className={styles.heroText}>
          <p className={styles.kicker}>City report card</p>
          <h2>{report.city}</h2>
          <p className={styles.heroYears}>{report.year_a} → {report.year_b}{scored && <> · Grade <b>{scored.grade}</b></>}{report.area_km2 ? ` · area ${Math.round(report.area_km2).toLocaleString("en")} km²` : ""}</p>
          {scored ? report.meaning && <p><b>What this means:</b> {report.meaning}</p> : <p>{NO_SCORE}</p>}
          <ul className={styles.list}>{report.notes.map((n) => <li key={n}>{n}</li>)}</ul>
          <div className={styles.row}>
            <button className={styles.secondary} type="button" onClick={share}>Share summary</button>
          </div>
          {shared && <output className={styles.note}>{shared}</output>}
        </div>
      </div>
      <div className={styles.card}>
        <h2>What changed</h2>
        {report.land_note && <p className={styles.note}>{report.land_note}</p>}
        <div className={styles.metricGrid}>
          {rows.map((row) => {
            const delta = change[row.delta];
            const t = cityChangeTone(row.delta, delta);
            const [ya, yb] = yearsOf(report, row);
            return (
              <div key={row.key} className={`${styles.metricCard} ${styles["tone_" + t]}`}>
                <span className={styles.metricLabel}>{row.label}</span>
                <b className={styles.metricDelta}>{signed(delta, row.unit === "%" ? " points" : row.unit)}</b>
                <span>{value(a[row.key], row.unit)} in {ya} → {value(b[row.key], row.unit)} in {yb}</span>
                <small>{row.hint}</small>
                {report.weather_swing && (row.delta === "greenery_pp" || row.delta === "heat_c") && (
                  <small className={styles.weatherFlag}>Mostly the weather of those summers: treat with care</small>
                )}
              </div>
            );
          })}
          <div className={`${styles.metricCard} ${styles.tone_neutral}`}>
            <span className={styles.metricLabel}>Night lights</span>
            <b className={styles.metricDelta}>{lights.source === "sample" ? "Not available" : signed(lights.change_pct, "%")}</b>
            <span>{lights.note ?? (lights.source === "sample" ? "sample data, not real" : `${lights.year_a ?? report.year_a} → ${lights.year_b ?? report.year_b}, NASA Black Marble`)}</span>
            <small>brightness at night (activity, electricity)</small>
          </div>
          {flood && (
            <div
              className={`${styles.metricCard} ${
                (flood.high_share !== undefined && flood.high_share >= 0.2) || flood.level === "high" || flood.level === "very_high"
                  ? styles.tone_bad
                  : styles.tone_neutral
              }`}
            >
              <span className={styles.metricLabel}>{flood.rain ? "Flood risk" : "River-flood risk"}</span>
              <b className={styles.metricDelta}>{flood.level_label ?? "n/a"}</b>
              {flood.rain ? (
                <span>
                  Rivers: {flood.river?.level_label ?? "n/a"} · Heavy rain: {flood.rain.level_label}
                  {flood.rain.usual_wettest_day_mm !== undefined ? ` (usual wettest day ${Math.round(flood.rain.usual_wettest_day_mm)} mm)` : ""}
                </span>
              ) : (
                <span>{flood.headline ?? flood.note}</span>
              )}
              <small><Link href="/floods/risk">See the map on the Floods page</Link></small>
            </div>
          )}
        </div>
        <details className={styles.details}>
          <summary>Table of all measurements</summary>
          <table className={styles.table}>
            <thead><tr><th>Measurement</th><th>Earlier</th><th>Later</th><th>Change</th></tr></thead>
            <tbody>
              {rows.map((row) => {
                const [ya, yb] = yearsOf(report, row);
                return <tr key={row.key}><td>{row.label}</td><td>{value(a[row.key], row.unit)} ({ya})</td><td>{value(b[row.key], row.unit)} ({yb})</td><td>{signed(change[row.delta], row.unit === "%" ? " points" : row.unit)}</td></tr>;
              })}
              <tr><td>Night lights</td><td colSpan={2}>{lights.note ?? (lights.source === "sample" ? "sample data, not real" : "NASA Black Marble")}</td><td>{signed(lights.change_pct, "%")}</td></tr>
              <tr><td>Cloud-free ground in the pictures</td><td>{a.clear_pct}%</td><td>{b.clear_pct}%</td><td>—</td></tr>
            </tbody>
          </table>
        </details>
      </div>
      <div className={styles.card}>
        <h2>Before and after</h2>
        <BeforeAfterSlider
          beforeSrc={`data:image/png;base64,${report.images.a}`}
          afterSrc={`data:image/png;base64,${report.images.b}`}
          beforeDate={`${report.year_a}`}
          afterDate={`${report.year_b}`}
        />
        <div className={styles.maps} style={{ marginTop: 14 }}>
          {(["a", "b"] as const).map((k) => (
            <figure key={k}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img style={{ imageRendering: "auto" }} src={`data:image/png;base64,${report.images[k]}`} alt={`${report.city} from Landsat in ${report[`year_${k}`]}`} />
              <figcaption>{pictures(k)}</figcaption>
            </figure>
          ))}
        </div>
      </div>
      <div className={styles.card}>
        <h2>How reliable is it?</h2>
        <p>{report.method}</p>
        <ul className={styles.list}>{report.caveats.map((c) => <li key={c}>{c}</li>)}</ul>
        <p>{report.score_explained ?? SCORE_EXPLAINED}</p>
        <p className={styles.note}>{report.credits.join(" ")}</p>
      </div>
      <AccuracyNote models={["city-report"]} />
    </>
  );
}
