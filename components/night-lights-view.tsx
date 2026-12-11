"use client";
import { useEffect, useState } from "react";
import PlacePicker from "@/components/place-picker";
import TrendChart, { type Point } from "@/components/trend-chart";
import { useSatQuery } from "@/components/satquery-provider";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import styles from "./insights.module.css";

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
  summary: string;
  caveats: string[];
  credit: string;
};
type Status = { token_configured: boolean; sample: boolean; first_year: number; latest_year: number };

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
        <PlacePicker />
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
    </section>
  );
}

function NightLightsResult({ report }: { report: NightLightsReport }) {
  const last = report.series[report.series.length - 1];
  return (
    <>
      <div className={styles.card}>
        <h2>Summary</h2>
        <p className={styles.summary}>{report.summary}</p>
        <div className={styles.stats}>
          <div className={styles.stat}><b>{report.change_pct === null ? "n/a" : `${report.change_pct > 0 ? "+" : ""}${report.change_pct}%`}</b><span>change {report.series[0]?.period}–{last?.period}</span></div>
          <div className={styles.stat}><b>{last?.mean ?? "n/a"}</b><span>average brightness {last?.period} ({report.unit})</span></div>
          <div className={styles.stat}><b>{report.blackouts.length}</b><span>possible blackouts found</span></div>
        </div>
      </div>
      <div className={styles.card}>
        <h2>Map of night-time brightness</h2>
        <div className={styles.maps}>
          {(["first", "last"] as const).map((k) => (
            <figure key={k}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={`data:image/png;base64,${report.maps[k].png}`} alt={`Night lights in ${report.maps[k].period}`} />
              <figcaption>{report.maps[k].period}</figcaption>
            </figure>
          ))}
        </div>
        <div className={styles.legend}><span>Dark</span><span className={styles.ramp} aria-hidden="true" /><span>Bright</span><span>· grey = no valid data</span></div>
      </div>
      <div className={styles.card}>
        <h2>Trend by year</h2>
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
        <h2>Brightest and darkest parts</h2>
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
