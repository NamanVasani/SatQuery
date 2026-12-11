"use client";
import { useState } from "react";
import PlacePicker from "@/components/place-picker";
import { useSatQuery } from "@/components/satquery-provider";
import { API_URL, apiError, apiFetch } from "@/lib/api";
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
  const { bbox, place, hasSelectedLocation } = useSatQuery();
  const [yearA, setYearA] = useState(LAST - 5);
  const [yearB, setYearB] = useState(LAST);
  const [busy, setBusy] = useState<"" | "build" | "pdf">("");
  const [error, setError] = useState("");
  const [report, setReport] = useState<CityReport | null>(null);
  const city = place.replace(/ — (city|state\/province)$/, "");
  const body = () => JSON.stringify({ bbox, city, year_a: yearA, year_b: yearB });

  const build = async () => {
    setBusy("build");
    setError("");
    try {
      const response = await apiFetch(`${API_URL}/api/cityreport/build`, { method: "POST", headers: { "Content-Type": "application/json" }, body: body() });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiError(payload, "The city report could not be made. Try again."));
      setReport(payload as CityReport);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The city report could not be made.");
    } finally {
      setBusy("");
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

  return (
    <section className={`module-page ${styles.page}`}>
      <header className="page-heading">
        <p>CITY REPORT</p>
        <h1>City growth report card</h1>
        <span>
          Pick a city and two years. You get greenery, built-up land, water, summer ground heat and night lights for
          both years, a score out of 100 and a PDF. It uses free Landsat and NASA data, not the Copernicus quota.
        </span>
      </header>
      <div className={styles.card}>
        <h2>Choose city and years</h2>
        <PlacePicker map />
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
          <button className={styles.button} type="button" onClick={build} disabled={!!busy || !hasSelectedLocation}>
            {busy === "build" ? "Making the report…" : "Make report card"}
          </button>
          {report && (
            <button className={styles.secondary} type="button" onClick={pdf} disabled={!!busy}>
              {busy === "pdf" ? "Preparing PDF…" : "Download PDF"}
            </button>
          )}
        </div>
        <p className={styles.note}>The area must be city-sized (under about 65 km across). The first run reads two Landsat pictures and takes about a minute; repeats are instant.</p>
        {error && <p className={styles.error} role="alert">{error}</p>}
      </div>
      {report && <CityResult report={report} />}
    </section>
  );
}

function CityResult({ report }: { report: CityReport }) {
  const { a, b, change } = report.metrics;
  const rows: [string, keyof Metrics, string, string][] = [
    ["Greenery", "greenery_pct", "greenery_pp", "%"],
    ["Built-up", "built_pct", "built_pp", "%"],
    ["Water", "water_pct", "water_pp", "%"],
    ["Summer ground heat", "summer_heat_c", "heat_c", " °C"],
  ];
  const lights = report.night_lights;
  return (
    <>
      <div className={styles.card}>
        <h2>{report.city}: {report.year_a} → {report.year_b}</h2>
        <div className={styles.score}><b>{report.score}/100</b><span>Grade {report.grade}</span></div>
        <ul className={styles.list} style={{ marginTop: 14 }}>{report.notes.map((n) => <li key={n}>{n}</li>)}</ul>
      </div>
      <div className={styles.card}>
        <h2>Measurements</h2>
        <table className={styles.table}>
          <thead><tr><th>Metric</th><th>{report.year_a}</th><th>{report.year_b}</th><th>Change</th></tr></thead>
          <tbody>
            {rows.map(([label, key, dkey, unit]) => (
              <tr key={key}><td>{label}</td><td>{a[key] ?? "n/a"}{a[key] === null ? "" : unit}</td><td>{b[key] ?? "n/a"}{b[key] === null ? "" : unit}</td><td>{signed(change[dkey], unit === "%" ? " pts" : unit)}</td></tr>
            ))}
            <tr><td>Night lights</td><td colSpan={2}>{lights.note ?? (lights.source === "sample" ? "sample data, not real" : "NASA Black Marble")}</td><td>{signed(lights.change_pct, "%")}</td></tr>
          </tbody>
        </table>
      </div>
      <div className={styles.card}>
        <h2>Before and after</h2>
        <div className={styles.maps}>
          {(["a", "b"] as const).map((k) => (
            <figure key={k}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img style={{ imageRendering: "auto" }} src={`data:image/png;base64,${report.images[k]}`} alt={`${report.city} from Landsat in ${report["year_" + k as "year_a"]}`} />
              <figcaption>{report[`year_${k}`]} · {report.scenes[k].platform} · {report.scenes[k].date}</figcaption>
            </figure>
          ))}
        </div>
      </div>
      <div className={styles.card}>
        <h2>How it is worked out</h2>
        <p>{report.score_formula}</p>
        <p>{report.method}</p>
        <ul className={styles.list}>{report.caveats.map((c) => <li key={c}>{c}</li>)}</ul>
        <p className={styles.note}>{report.credits.join(" ")}</p>
      </div>
    </>
  );
}
