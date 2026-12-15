"use client";
import { askForArea } from "@/lib/area-guard";
import { PreviewPicture, useQuickPreview } from "@/components/preview-picture";
import { notifyOutput } from "@/components/module-jobs";
import { useEffect, useState, useRef } from "react";
import { AskedNote, useAskHandoff } from "@/components/ask-handoff";
import PlacePicker from "@/components/place-picker";
import { useSatQuery } from "@/components/satquery-provider";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { NATURAL_EARTH } from "@/lib/reports";
import BeforeAfterSlider from "@/components/before-after-slider";
import { cityChangeTone } from "@/lib/result-summary";
import styles from "./insights.module.css";

type Metrics = { greenery_pct: number; built_pct: number; water_pct: number; summer_heat_c: number | null; clear_pct: number };
type Scene = { scene: string; date: string; platform: string; season: string };
type CityReport = {
  city: string;
  year_a: number;
  year_b: number;
  metrics: { a: Metrics; b: Metrics; change: Record<string, number | null> };
  night_lights: { change_pct: number | null; source?: string; note?: string };
  score: number;
  grade: string;
  score_formula: string;
  score_explained?: string;
  notes: string[];
  scenes: { a: Scene; b: Scene };
  images: { a: string; b: string };
  method: string;
  caveats: string[];
  credits: string[];
};

const LAST = new Date().getFullYear() - 1;
const YEARS = Array.from({ length: LAST - 1985 + 1 }, (_, i) => LAST - i);
const signed = (v: number | null | undefined, unit: string) => (v === null || v === undefined ? "n/a" : `${v > 0 ? "+" : ""}${v}${unit}`);

export default function CityReportView() {
  const { bbox, place, areaReady, saveExtraReport, selectedOption } = useSatQuery();
  const [yearA, setYearA] = useState(LAST - 5);
  const [yearB, setYearB] = useState(LAST);
  const [busy, setBusy] = useState<"" | "build" | "pdf">("");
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
  const body = () => JSON.stringify({ bbox, city, country: selectedOption?.country || undefined, year_a: yearA, year_b: yearB });

  const build = async () => {
    if (!areaReady) return askForArea();
    setBusy("build");
    setError("");
    // Sentinel-2 pictures exist from 2017: a quick look at the later year while the report is made.
    if (yearB >= 2017 && bbox) {
      const today = new Date().toISOString().slice(0, 10);
      const end = `${yearB}-12-31` < today ? `${yearB}-12-31` : today;
      quick.start("/api/satellite/image", { west: bbox[0], south: bbox[1], east: bbox[2], north: bbox[3], country: selectedOption?.country || undefined, date_from: `${yearB}-01-01`, date_to: end, max_cloud_cover: 20 });
    }
    try {
      const response = await apiFetch(`${API_URL}/api/cityreport/build`, { method: "POST", headers: { "Content-Type": "application/json" }, body: body() });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiError(payload, "The city report could not be made. Try again."));
      const made = payload as CityReport;
      setReport(made); notifyOutput("/city-report");
      void saveExtraReport({
        module: "City report",
        question: `How did ${made.city} change from ${made.year_a} to ${made.year_b}?`,
        answer: `City score ${made.score}/100, grade ${made.grade}.`,
        details: made.notes,
        limitations: made.caveats,
        credits: [...made.credits, NATURAL_EARTH],
        images: { [`Before ${made.year_a}`]: made.images.a, [`After ${made.year_b}`]: made.images.b },
      }).catch(() => setError("The result is shown, but it could not be saved to Reports."));
    } catch (err) {
      setError(err instanceof Error ? err.message : "The city report could not be made."); notifyOutput("/city-report", false, err instanceof Error ? err.message : "");;
    } finally {
      setBusy("");
      quick.clear();
    }
  };

  const pdf = async () => {
    setBusy("pdf");
    setError("");
    try {
      const response = await apiFetch(`${API_URL}/api/cityreport/pdf`, { method: "POST", headers: { "Content-Type": "application/json" }, body: body() });
      if (!response.ok) throw new Error(apiError(await response.json().catch(() => null), "The PDF could not be made."));
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `city-report-${(report?.city || "city").replace(/[^A-Za-z0-9]+/g, "-")}-${yearA}-${yearB}.pdf`;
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
        <h1>City growth report card</h1>
        <span>
          Pick a city and two years. You get greenery, built-up land, water, summer ground heat and night lights for
          both years, a score out of 100 and a PDF. It uses free satellite data from NASA and the US Geological Survey.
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
          <button className={styles.button} type="button" onClick={build} disabled={!!busy}>
            {busy === "build" ? "Making the report…" : "Make report card"}
          </button>
          {report && (
            <button className={styles.secondary} type="button" onClick={pdf} disabled={!!busy}>
              {busy === "pdf" ? "Preparing PDF…" : "Download PDF"}
            </button>
          )}
        </div>
        <p className={styles.note}>The area must be city-sized (under about 65 km across). The first run takes about a minute; repeats are instant.</p>
        {error && <p className={styles.error} role="alert">{error}</p>}
      </div>
      <div className="layout-a-result">
        {report ? (
          <CityResult report={report} />
        ) : (
          <div className={styles.card}>
            <h2>Result</h2>
            <div className="module-empty"><p>{busy === "build" ? "Making the report…" : "Your result will appear here."}</p><span>Choose a city and two years, then press “Make report card”.</span>{busy === "build" && quick.src && <PreviewPicture src={quick.src} alt={`${city} in ${yearB}`} label={`${city} in ${yearB}`} />}</div>
          </div>
        )}
      </div>
      </div>
    </section>
  );
}

const METRIC_ROWS: { label: string; key: keyof Metrics; delta: "greenery_pp" | "built_pp" | "water_pp" | "heat_c"; unit: string; hint: string }[] = [
  { label: "Greenery", key: "greenery_pct", delta: "greenery_pp", unit: "%", hint: "share of the city with plants" },
  { label: "Built-up", key: "built_pct", delta: "built_pp", unit: "%", hint: "roofs, roads and paved ground" },
  { label: "Water", key: "water_pct", delta: "water_pp", unit: "%", hint: "lakes, rivers and ponds" },
  { label: "Summer ground heat", key: "summer_heat_c", delta: "heat_c", unit: " °C", hint: "land surface temperature" },
];

const SCORE_EXPLAINED =
  "How the score works: 50 means the city stayed about the same. More greenery, more water or a cooler summer push the score up; losing greenery or water, a hotter summer or a lot of new building push it down. Night lights count a little. The score always stays between 0 and 100.";
/** "landsat-8" -> "satellite picture (Landsat 8)" (older saved reports carry the raw name). */
function satelliteLabel(platform: string) {
  const name = (platform || "").replace(/[-_]/g, " ").trim().replace(/\b\w/g, (c) => c.toUpperCase());
  return name ? `satellite picture (${name})` : "satellite picture";
}

function gradeTone(score: number) {
  return score >= 70 ? "good" : score >= 45 ? "fair" : "low";
}

/** Plain-text summary for copying or sharing (only the measured numbers). */
function shareText(report: CityReport) {
  const { a, b, change } = report.metrics;
  const lines = [
    `${report.city} city report card ${report.year_a} → ${report.year_b}: ${report.score}/100 (grade ${report.grade})`,
    ...METRIC_ROWS.map((row) => `${row.label}: ${a[row.key] ?? "n/a"}${a[row.key] === null ? "" : row.unit} → ${b[row.key] ?? "n/a"}${b[row.key] === null ? "" : row.unit} (${signed(change[row.delta], row.unit === "%" ? " pts" : row.unit)})`),
    report.night_lights.source === "sample" ? "Night lights: not available (only sample data)" : `Night lights: ${signed(report.night_lights.change_pct, "%")}`,
    "Made with SatQuery AI (Landsat, NASA Black Marble).",
  ];
  return lines.join("\n");
}

function CityResult({ report }: { report: CityReport }) {
  const { a, b, change } = report.metrics;
  const lights = report.night_lights;
  const [shared, setShared] = useState("");
  const tone = gradeTone(report.score);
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
  return (
    <>
      <div className={`${styles.card} ${styles.reportHero}`}>
        <div className={`${styles.scoreRing} ${styles["tone_" + tone]}`} style={{ ["--score" as string]: `${Math.max(0, Math.min(100, report.score))}` }}>
          <b>{report.score}</b>
          <span>of 100</span>
        </div>
        <div className={styles.heroText}>
          <p className={styles.kicker}>City report card</p>
          <h2>{report.city}</h2>
          <p className={styles.heroYears}>{report.year_a} → {report.year_b} · Grade <b>{report.grade}</b></p>
          <ul className={styles.list}>{report.notes.map((n) => <li key={n}>{n}</li>)}</ul>
          <div className={styles.row}>
            <button className={styles.secondary} type="button" onClick={share}>Share summary</button>
          </div>
          {shared && <output className={styles.note}>{shared}</output>}
        </div>
      </div>
      <div className={styles.card}>
        <h2>What changed</h2>
        <div className={styles.metricGrid}>
          {METRIC_ROWS.map((row) => {
            const delta = change[row.delta];
            const t = cityChangeTone(row.delta, delta);
            return (
              <div key={row.key} className={`${styles.metricCard} ${styles["tone_" + t]}`}>
                <span className={styles.metricLabel}>{row.label}</span>
                <b className={styles.metricDelta}>{signed(delta, row.unit === "%" ? " pts" : row.unit)}</b>
                <span>{a[row.key] ?? "n/a"}{a[row.key] === null ? "" : row.unit} in {report.year_a} → {b[row.key] ?? "n/a"}{b[row.key] === null ? "" : row.unit} in {report.year_b}</span>
                <small>{row.hint}</small>
              </div>
            );
          })}
          <div className={`${styles.metricCard} ${styles.tone_neutral}`}>
            <span className={styles.metricLabel}>Night lights</span>
            <b className={styles.metricDelta}>{lights.source === "sample" ? "Not available" : signed(lights.change_pct, "%")}</b>
            <span>{lights.note ?? (lights.source === "sample" ? "sample data, not real" : "NASA Black Marble")}</span>
            <small>brightness at night (activity, electricity)</small>
          </div>
        </div>
        <details className={styles.details}>
          <summary>Table of all measurements</summary>
          <table className={styles.table}>
            <thead><tr><th>Metric</th><th>{report.year_a}</th><th>{report.year_b}</th><th>Change</th></tr></thead>
            <tbody>
              {METRIC_ROWS.map((row) => (
                <tr key={row.key}><td>{row.label}</td><td>{a[row.key] ?? "n/a"}{a[row.key] === null ? "" : row.unit}</td><td>{b[row.key] ?? "n/a"}{b[row.key] === null ? "" : row.unit}</td><td>{signed(change[row.delta], row.unit === "%" ? " pts" : row.unit)}</td></tr>
              ))}
              <tr><td>Night lights</td><td colSpan={2}>{lights.note ?? (lights.source === "sample" ? "sample data, not real" : "NASA Black Marble")}</td><td>{signed(lights.change_pct, "%")}</td></tr>
              <tr><td>Clear pixels</td><td>{a.clear_pct}%</td><td>{b.clear_pct}%</td><td>—</td></tr>
            </tbody>
          </table>
        </details>
      </div>
      <div className={styles.card}>
        <h2>Before and after</h2>
        <BeforeAfterSlider
          beforeSrc={`data:image/png;base64,${report.images.a}`}
          afterSrc={`data:image/png;base64,${report.images.b}`}
          beforeDate={`${report.year_a} · ${report.scenes.a.date}`}
          afterDate={`${report.year_b} · ${report.scenes.b.date}`}
        />
        <div className={styles.maps} style={{ marginTop: 14 }}>
          {(["a", "b"] as const).map((k) => (
            <figure key={k}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img style={{ imageRendering: "auto" }} src={`data:image/png;base64,${report.images[k]}`} alt={`${report.city} from Landsat in ${report["year_" + k as "year_a"]}`} />
              <figcaption>{report[`year_${k}`]} · {satelliteLabel(report.scenes[k].platform)} · {report.scenes[k].date}</figcaption>
            </figure>
          ))}
        </div>
      </div>
      <div className={styles.card}>
        <h2>How it is worked out</h2>
        <p>{report.score_explained ?? SCORE_EXPLAINED}</p>
        <p>{report.method}</p>
        <ul className={styles.list}>{report.caveats.map((c) => <li key={c}>{c}</li>)}</ul>
        <p className={styles.note}>{report.credits.join(" ")}</p>
      </div>
    </>
  );
}
