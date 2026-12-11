"use client";
import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import PlacePicker from "@/components/place-picker";
import TrendChart, { type Point } from "@/components/trend-chart";
import { useSatQuery } from "@/components/satquery-provider";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import styles from "./insights.module.css";
import type { FreeMap } from "@/components/night-lights-map";

const NightLightsMap = dynamic(() => import("@/components/night-lights-map"), {
  ssr: false,
  loading: () => <output className="night-map-canvas">Loading map…</output>,
});

type SubArea = { name: string; mean: number; change_pct: number | null };
type Blackout = { period: string; drop_pct: number; recovered_by: string | null };
export type NightLightsReport = {
  sample: boolean;
  unit: string;
  series: (Point & { valid_fraction: number })[];
  monthly: Point[];
  missing_periods: string[];
  change_pct: number | null;
  brightest: SubArea[];
  darkest: SubArea[];
  blackouts: Blackout[];
  maps: { first: { period: string; png: string }; last: { period: string; png: string } };
  bbox: number[];
  summary: string;
  caveats: string[];
  credit: string;
};
type Status = { token_configured: boolean; sample: boolean; first_year: number; latest_year: number; free_map?: FreeMap };
type Box = [number, number, number, number];

const years = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, i) => from + i);

export default function NightLightsView() {
  const { bbox, place, hasSelectedLocation } = useSatQuery();
  const [status, setStatus] = useState<Status | null>(null);
  const [start, setStart] = useState(0);
  const [end, setEnd] = useState(0);
  const [monthly, setMonthly] = useState(false);
  const [monthlyYear, setMonthlyYear] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [report, setReport] = useState<NightLightsReport | null>(null);

  useEffect(() => {
    apiFetch(`${API_URL}/api/nightlights/status`)
      .then((r) => (r.ok ? (r.json() as Promise<Status>) : null))
      .then((s) => {
        if (!s) return;
        setStatus(s);
        setEnd(s.latest_year);
        setStart(Math.max(s.first_year, s.latest_year - 10));
        setMonthlyYear(s.latest_year);
      })
      .catch(() => setError("The SatQuery server is not answering."));
  }, []);

  const run = async () => {
    setBusy(true);
    setError("");
    try {
      const response = await apiFetch(`${API_URL}/api/nightlights/analyze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bbox, place, start_year: start, end_year: end, monthly_year: monthly ? monthlyYear : null }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiError(body, "Night lights could not be measured. Try again."));
      setReport(body as NightLightsReport);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Night lights could not be measured.");
    } finally {
      setBusy(false);
    }
  };

  const range = status ? years(status.first_year, status.latest_year) : [];
  const box = bbox as Box;
  return (
    <section className={`module-page ${styles.page}`}>
      <header className="page-heading">
        <p>NIGHT LIGHTS</p>
        <h1>Night-lights economy view</h1>
        <span>
          How bright an area is at night, year by year, from NASA&apos;s Black Marble satellite product. Brighter usually
          means more electricity, people and activity; a sudden drop can mean a blackout. It does not use the
          Copernicus quota.
        </span>
      </header>
      {status?.sample && (
        <div className={styles.banner} role="note">
          <b>Sample mode.</b> No NASA Earthdata token is set, so the numbers below are made-up sample data to show how
          the page works. An admin can add a free NASA Earthdata token to show real measurements.
        </div>
      )}
      <div className={styles.card}>
        <h2>Choose area and years</h2>
        <PlacePicker map />
        <div className={styles.row}>
          <label className={styles.field}>
            From year
            <select value={start} onChange={(e) => setStart(Number(e.target.value))} disabled={busy}>
              {range.map((y) => <option key={y}>{y}</option>)}
            </select>
          </label>
          <label className={styles.field}>
            To year
            <select value={end} onChange={(e) => setEnd(Number(e.target.value))} disabled={busy}>
              {range.map((y) => <option key={y}>{y}</option>)}
            </select>
          </label>
          <label className={styles.check}>
            <input type="checkbox" checked={monthly} onChange={(e) => setMonthly(e.target.checked)} disabled={busy} />
            Check every month of
          </label>
          <label className={styles.field}>
            <span className="sr-only">Month year</span>
            <select value={monthlyYear} onChange={(e) => setMonthlyYear(Number(e.target.value))} disabled={busy || !monthly}>
              {range.map((y) => <option key={y}>{y}</option>)}
            </select>
          </label>
          <button className={styles.button} type="button" onClick={run} disabled={busy || !hasSelectedLocation || !status}>
            {busy ? "Measuring night lights…" : "Show night lights"}
          </button>
        </div>
        <p className={styles.note}>
          The first real run downloads NASA tiles (about 100 MB per year) and can take a few minutes; later runs for
          the same years are instant from the cache.
        </p>
        {error && <p className={styles.error} role="alert">{error}</p>}
      </div>
      {report && <NightLightsResult report={report} />}
      {status?.free_map && hasSelectedLocation && (
        <NightMaps box={(report?.bbox as Box | undefined) ?? box} freeMap={status.free_map} report={report} />
      )}
      {report && <NightLightsDetails report={report} />}
    </section>
  );
}

function NightLightsResult({ report }: { report: NightLightsReport }) {
  const last = report.series[report.series.length - 1];
  const tag = report.sample ? " (sample, not real)" : "";
  return (
    <>
      <div className={styles.card}>
        <h2>Summary{tag}</h2>
        <p className={styles.summary}>{report.summary}</p>
        <div className={styles.stats}>
          <div className={styles.stat}><b>{report.change_pct === null ? "n/a" : `${report.change_pct > 0 ? "+" : ""}${report.change_pct}%`}</b><span>change {report.series[0]?.period}–{last?.period}{tag}</span></div>
          <div className={styles.stat}><b>{last?.mean ?? "n/a"}</b><span>average brightness {last?.period} ({report.unit}){tag}</span></div>
          <div className={styles.stat}><b>{report.blackouts.length}</b><span>possible blackouts found{tag}</span></div>
        </div>
      </div>
    </>
  );
}

function NightMaps({ box, freeMap, report }: { box: Box; freeMap: FreeMap; report: NightLightsReport | null }) {
  const measured = report && !report.sample;
  // Real measurements: the measured picture of each chosen year sits on top of NASA's picture.
  // No token: the numbers are samples, so only NASA's real free picture is shown (2012 and 2016).
  const panels = measured
    ? (["first", "last"] as const).map((k) => ({
        key: k,
        title: `Measured brightness, ${report.maps[k].period}`,
        year: freeMap.years.reduce((a, b) => (Math.abs(b - Number(report.maps[k].period)) < Math.abs(a - Number(report.maps[k].period)) ? b : a)),
        overlay: { png: report.maps[k].png, opacity: 0.85 },
      }))
    : freeMap.years.map((y) => ({ key: String(y), title: `Real NASA night-lights picture, ${y}`, year: y, overlay: null }));
  return (
    <div className={styles.card}>
      <h2>Map of night-time brightness</h2>
      <p className={styles.note}>
        {measured
          ? "The coloured box is your area, measured by NASA Black Marble. Around it you see NASA's free night-lights picture."
          : "This map is real: NASA's Black Marble night-lights picture (free, no key). The dashed blue box is your area. Zoom with the mouse wheel or + / −."}
      </p>
      <div className={styles.maps}>
        {panels.map((p) => (
          <figure key={p.key}>
            <NightLightsMap bbox={box} freeMap={freeMap} year={p.year} overlay={p.overlay} label={p.title} />
            <figcaption>{p.title}</figcaption>
          </figure>
        ))}
      </div>
      <div className={styles.legend}>
        <span>Dark</span><span className={measured ? styles.ramp : styles.rampNasa} aria-hidden="true" /><span>Bright city lights</span>
        {measured && <span>· grey = no valid data</span>}
      </div>
      {report?.sample && (
        <p className={styles.note}>
          NASA&apos;s free picture only exists for 2012 and 2016 and has no numbers. The numbers on this page are sample
          data until a NASA Earthdata token is added.
        </p>
      )}
      <p className={styles.note}>{freeMap.credit}.</p>
    </div>
  );
}

function NightLightsDetails({ report }: { report: NightLightsReport }) {
  return (
    <>
      <div className={styles.card}>
        <h2>Trend by year{report.sample ? " (sample, not real)" : ""}</h2>
        <TrendChart points={report.series} unit={report.unit} label="Average night-time brightness per year" />
        {report.missing_periods.length > 0 && <p className={styles.note}>No NASA file yet for: {report.missing_periods.join(", ")}.</p>}
        {report.monthly.length > 0 && (
          <>
            <h3>Month by month</h3>
            <TrendChart points={report.monthly} unit={report.unit} label="Average night-time brightness per month" />
          </>
        )}
      </div>
      <div className={styles.card}>
        <h2>Brightest and darkest parts{report.sample ? " (sample, not real)" : ""}</h2>
        <p className={styles.note}>The area is split into a 4 × 4 grid; each part is named by where it sits.</p>
        <table className={styles.table}>
          <thead><tr><th>Part</th><th>Brightness ({report.unit})</th><th>Change</th></tr></thead>
          <tbody>
            {[...report.brightest.map((p) => ["Brightest", p] as const), ...report.darkest.map((p) => ["Darkest", p] as const)].map(([kind, p], i) => (
              <tr key={i}><td>{kind}: {p.name}</td><td>{p.mean}</td><td>{p.change_pct === null ? "n/a" : `${p.change_pct > 0 ? "+" : ""}${p.change_pct}%`}</td></tr>
            ))}
          </tbody>
        </table>
        <h3>Blackout check (sudden drops of 30% or more)</h3>
        {report.blackouts.length ? (
          <ul className={styles.list}>
            {report.blackouts.map((b) => (
              <li key={b.period}>{b.period}: {b.drop_pct}% vs the periods before{b.recovered_by ? `, recovered by ${b.recovered_by}` : ", not yet recovered"}.</li>
            ))}
          </ul>
        ) : <p className={styles.note}>No sudden drop found. Tick “Check every month” for a finer check.</p>}
      </div>
      <div className={styles.card}>
        <h2>Read this before using the numbers</h2>
        <ul className={styles.list}>{report.caveats.map((c) => <li key={c}>{c}</li>)}</ul>
        <p className={styles.note}>{report.credit}</p>
      </div>
    </>
  );
}
