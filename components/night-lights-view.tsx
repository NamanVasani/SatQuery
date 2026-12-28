"use client";
import { askForArea } from "@/lib/area-guard";
import { notifyOutput } from "@/components/module-jobs";
import dynamic from "next/dynamic";
import { useEffect, useMemo, useRef, useState } from "react";
import { AskedNote, useAskHandoff } from "@/components/ask-handoff";
import PlacePicker from "@/components/place-picker";
import TrendChart, { type Point } from "@/components/trend-chart";
import { useSatQuery } from "@/components/satquery-provider";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { NATURAL_EARTH } from "@/lib/reports";
import { countryMainParts, type CountryGeometry } from "@/lib/country-shape";
import ReadyPlaces, { LiveNote, ReadyOnlyNote, RunError } from "@/components/ready-places";
import { useAuth } from "@/components/auth-provider";
import RunProgress from "@/components/run-progress";
import styles from "./insights.module.css";
import { fmtBrightness, splitCappedParts } from "@/lib/night-lights-format";
import type { FreeMap } from "@/components/night-lights-map";

const fmt = fmtBrightness;

const CountryLightsMap = dynamic(() => import("@/components/country-lights-map"), {
  ssr: false,
  loading: () => <output className="night-map-canvas">Loading map…</output>,
});
const NightLightsMap = dynamic(() => import("@/components/night-lights-map"), {
  ssr: false,
  loading: () => <output className="night-map-canvas">Loading map…</output>,
});

type SubArea = { name: string; mean: number; change_pct: number | null };
type Blackout = { period: string; drop_pct: number; recovered_by: string | null };
export type NightLightsReport = {
  sample: boolean;
  /** "country" = whole-country view, cut out along the border. */
  scope?: "country";
  country_name?: string;
  /** The parts of the country actually drawn (far-away islands left out, parts across 180° moved). */
  geometry?: CountryGeometry;
  left_out_parts?: number;
  pixel_km?: number;
  unit: string;
  series: (Point & { valid_fraction: number })[];
  monthly: Point[];
  missing_periods: string[];
  change_pct: number | null;
  brightest: SubArea[];
  darkest: SubArea[];
  blackouts: Blackout[];
  maps: {
    first: { period: string; png: string };
    last: { period: string; png: string };
    growth?: { period: string; png: string };
  };
  legend?: { value: number; color: string }[];
  growth?: {
    from: string;
    to: string;
    brightness_change_pct: number | null;
    lit_km2_from: number | null;
    lit_km2_to: number | null;
    lit_area_change_pct: number | null;
    newly_lit_km2: number | null;
    colour_scale_pct: number;
  };
  lit_threshold?: number;
  capped_share?: number;
  source?: string;
  source_label?: string;
  bbox: number[];
  summary: string;
  caveats: string[];
  credit: string;
};
type Status = {
  token_configured: boolean;
  sample: boolean;
  mode?: "nasa" | "nasa_free" | "sample";
  first_year: number;
  latest_year: number;
  free_map?: FreeMap;
};
type Box = [number, number, number, number];

const years = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, i) => from + i);

export default function NightLightsView() {
  const { bbox, place, hasSelectedLocation, areaReady, saveExtraReport, selectedOption, countryShapes } = useSatQuery();
  // Only a country chosen (no state, city or own box): this page then shows the whole country.
  const countryShape = selectedOption?.kind === "country" ? (countryShapes[selectedOption.country] ?? null) : null;
  const { light } = useAuth();
  const wholeCountry = Boolean(
    countryShape && selectedOption && selectedOption.bbox.every((value, index) => value === bbox[index]),
  );
  const countryName = selectedOption?.countryName || place;
  // The main country (far-away islands left out; Russia and Fiji kept in one piece across 180°).
  const countryParts = useMemo(() => (countryShape ? countryMainParts(countryShape) : null), [countryShape]);
  const countryBox = countryParts ? (countryParts.box as Box) : null;
  const [status, setStatus] = useState<Status | null>(null);
  const [start, setStart] = useState(0);
  const [end, setEnd] = useState(0);
  const [monthly, setMonthly] = useState(false);
  const [monthlyYear, setMonthlyYear] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [report, setReport] = useState<NightLightsReport | null>(null);
  const [autoRun, setAutoRun] = useState(0);
  const autoDone = useRef(0);
  // Years named in an Ask SatQuery question ("… from 2019 to 2024") are used for that run.
  const askedYears = useRef<{ start: number; end: number } | null>(null);
  const asked = useAskHandoff("/night-lights", (next) => {
    const { before_year: from, after_year: to } = next.plan;
    askedYears.current = from && to ? { start: from, end: to } : null;
    setAutoRun((n) => n + 1);
  });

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

  const run = async (years?: { start: number; end: number } | null) => {
    // A country on its own is enough here (whole-country view); otherwise a state, city or box is needed.
    if (!wholeCountry && !areaReady) return askForArea();
    const latest = status?.latest_year ?? end;
    const first = status?.first_year ?? start;
    const from = years ? Math.min(Math.max(years.start, first), latest) : start;
    const to = years ? Math.min(Math.max(years.end, from), latest) : end;
    if (years) {
      setStart(from);
      setEnd(to);
    }
    if (from > to) {
      setError("“From year” must be the same as or before “To year”.");
      return;
    }
    setBusy(true);
    setError("");
    setReport(null);
    try {
      const response = wholeCountry && countryShape && selectedOption
        ? await apiFetch(`${API_URL}/api/nightlights/country`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ country: selectedOption.country, name: countryName, geometry: countryShape, start_year: from, end_year: to, monthly_year: monthly ? monthlyYear : null }),
          })
        : await apiFetch(`${API_URL}/api/nightlights/analyze`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ bbox, place, country: selectedOption?.country || undefined, start_year: from, end_year: to, monthly_year: monthly ? monthlyYear : null }),
          });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiError(body, "Night lights could not be measured. Try again."));
      const lights = body as NightLightsReport;
      setReport(lights); notifyOutput("/night-lights");
      void saveExtraReport({
        module: "Night lights",
        question: `How have night lights changed from ${from} to ${to}${lights.scope === "country" ? ` across ${countryName}` : ""}?`,
        answer: lights.summary,
        details: [
          ...lights.brightest.map((a) => `Brightest: ${a.name}`),
          ...lights.darkest.map((a) => `Darkest: ${a.name}`),
        ],
        // A pale last-year map is the free-mode ceiling, not a drawing bug: say so in the PDF too.
        limitations: [
          ...(lights.capped_share !== undefined && lights.capped_share >= 0.2
            ? [`${Math.round(lights.capped_share * 100)}% of the ${to} map is at the brightest level the free NASA pictures can show, so that map looks flat and pale.`]
            : []),
          ...lights.caveats,
        ],
        credits: [lights.credit, NATURAL_EARTH].filter(Boolean),
        images: {
          [`Night lights ${lights.maps.first.period}`]: lights.maps.first.png,
          [`Night lights ${lights.maps.last.period}`]: lights.maps.last.png,
          ...(lights.maps.growth ? { [`Growth ${lights.maps.growth.period}`]: lights.maps.growth.png } : {}),
        },
      }).catch(() => setError("The result is shown, but it could not be saved to Reports."));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Night lights could not be measured."); notifyOutput("/night-lights", false, err instanceof Error ? err.message : "");;
    } finally {
      setBusy(false);
    }
  };

  const range = status ? years(status.first_year, status.latest_year) : [];
  const box = bbox as Box;
  // Ask SatQuery handed over a place: run once the place and the year range are ready.
  const autoRunFn = useRef(run);
  useEffect(() => {
    autoRunFn.current = run;
  });
  useEffect(() => {
    if (!autoRun || !status || autoDone.current === autoRun) return;
    autoDone.current = autoRun;
    void autoRunFn.current(askedYears.current);
  }, [autoRun, status]);

  return (
    <section className={`module-page ${styles.page}`}>
      <header className="page-heading">
        <p>Night lights</p>
        <h1>Night-lights economy view</h1>
        <span>
          How bright an area is at night, year by year, from NASA&apos;s Black Marble satellite product. Brighter usually
          means more electricity, people and activity; a sudden drop can mean a blackout.
        </span>
      </header>
      <AskedNote asked={asked} />
      <ReadyPlaces
        page="/night-lights"
        busy={busy || !status}
        onPick={(ready) => {
          askedYears.current = { start: ready.start_year!, end: ready.end_year! };
          setMonthly(false);
          setReport(null);
          setAutoRun((n) => n + 1);
        }}
      />
      {status?.mode === "nasa_free" && (
        <div className={styles.banner} role="note">
          <b>Real NASA data.</b> Each year is built from NASA&apos;s daily night-light pictures. Numbers are real but
          rounded, and the very brightest city centres are capped.
        </div>
      )}
      {status?.sample && (
        <div className={styles.banner} role="note">
          <b>Sample mode.</b> The numbers below are made-up sample data to show how the page works, not real
          measurements.
        </div>
      )}
      <div className="layout-a-grid">
      <PlacePicker map wholeCountry />
      <div className={`${styles.card} layout-a-controls layout-a-run`}>
        <h2>Years</h2>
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
          {/* One field: the tick box is the label line, the year picker sits right under it like the other years. */}
          <div className={`${styles.field} ${styles.monthField}`}>
            <label className={styles.check}>
              <input type="checkbox" checked={monthly} onChange={(e) => setMonthly(e.target.checked)} disabled={busy} />
              Check every month of
            </label>
            <select
              aria-label="Year to check month by month"
              value={monthlyYear}
              onChange={(e) => setMonthlyYear(Number(e.target.value))}
              disabled={busy || !monthly}
            >
              {range.map((y) => <option key={y}>{y}</option>)}
            </select>
          </div>
          {!(light && wholeCountry) && (
            <button className={styles.button} type="button" onClick={() => void run()} disabled={busy || !status}>
              {busy ? "Measuring night lights…" : "Show night lights"}
            </button>
          )}
        </div>
        {light && wholeCountry && !busy && !report && (
          <ReadyOnlyNote page="/night-lights" busy={busy} reason={`A whole country needs the full version of SatQuery. Choose a city or state in ${countryName} from the list to check it live.`} />
        )}
        {!wholeCountry && !busy && <LiveNote>Live check, usually under a minute.</LiveNote>}
        {wholeCountry && !(light && !report) && (
          <p className={styles.note}>
            Whole {countryName}: the picture covers the entire country, cut out along its border.
            {countryParts?.leftOut ? " Far-away islands and overseas parts are left out so the country fills the picture." : ""}
          </p>
        )}
        {!busy && !light && <p className={styles.note}>
          {status?.mode === "sample"
            ? "Sample mode answers at once."
            : status?.mode === "nasa" && !wholeCountry
            ? "The first run can take a few minutes; later runs for the same years are instant."
            : "Usually 10–30 seconds the first time; later runs for the same years take under 10 seconds."}
        </p>}
        {busy && (
          <RunProgress
            mode={wholeCountry ? "nightcountry" : "night"}
            sizeWord={wholeCountry ? "for a whole country" : "for an area this size"}
            box={wholeCountry ? countryBox : (bbox as Box)}
            steps={[
              { label: `Fetch NASA's night pictures for ${start}–${end}${monthly ? ` and every month of ${monthlyYear}` : ""}`, done: false },
              { label: wholeCountry ? `Measure brightness inside the border of ${countryName}` : "Measure brightness in your area", done: false },
              { label: "Draw the Full HD maps and the year-by-year chart", done: false },
            ]}
          />
        )}
        <RunError message={error} className={styles.error} />
      </div>
      <div className="layout-a-result">
      {!report && wholeCountry && countryParts && countryBox && (
        <div className={styles.card}>
          <h2>{countryName}</h2>
          <p className={styles.note}>
            {busy
              ? `Measuring night lights across ${countryName}…`
              : light
              ? "Choose a city or state from the list, then press “Show night lights”."
              : `Press “Show night lights” to see the night-lights picture of the whole country for ${end || "the newest full year"}.`}
          </p>
          <div className={styles.maps}>
            <figure>
              <CountryLightsMap geometry={countryParts.geometry} box={countryBox} label={`Map of ${countryName}`} />
              <figcaption>{countryName}: the whole country</figcaption>
            </figure>
          </div>
        </div>
      )}
      {!report && !wholeCountry && !(status?.free_map && hasSelectedLocation) && (
        <div className={styles.card}>
          <h2>Result</h2>
          <div className="module-empty"><p>{busy ? "Measuring night lights…" : "Your result will appear here."}</p><span>Choose an area and years, then press “Show night lights”.</span></div>
        </div>
      )}
      {report && <NightLightsResult report={report} />}
      {report?.scope === "country" && (report.geometry ?? countryParts?.geometry) && (
        <CountryMaps report={report} geometry={(report.geometry ?? countryParts?.geometry) as CountryGeometry} />
      )}
      {status?.free_map && hasSelectedLocation && !wholeCountry && report?.scope !== "country" && (
        <NightMaps box={(report?.bbox as Box | undefined) ?? box} freeMap={status.free_map} report={report} />
      )}
      {report && <NightLightsDetails report={report} />}
      </div>
      </div>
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
          <div className={styles.stat}><b>{fmt(last?.mean)}</b><span>average brightness {last?.period}{tag}</span></div>
          <div className={styles.stat}><b>{report.blackouts.length}</b><span>possible blackouts found{tag}</span></div>
          {report.growth && report.growth.lit_km2_to !== null && (
            <div className={styles.stat}>
              <b>{Math.round(report.growth.lit_km2_to).toLocaleString()} km²</b>
              <span>
                lit ground in {report.growth.to}
                {report.growth.lit_area_change_pct !== null &&
                  ` (${report.growth.lit_area_change_pct > 0 ? "+" : ""}${report.growth.lit_area_change_pct}% since ${report.growth.from})`}
                {tag}
              </span>
            </div>
          )}
        </div>
        {report.source_label && <p className={styles.note}>Data: {report.source_label}.</p>}
        {report.source === "nasa_free" && (
          <p className={styles.note}>
            How to read free mode: brightness is measured from NASA&apos;s daily night pictures, which stop at a fixed
            brightness. {report.capped_share !== undefined && report.capped_share > 0
              ? `${(report.capped_share * 100).toFixed(1)}% of this area is at that limit, so the brightest centre may have grown more than shown.`
              : "No part of this area reaches that limit, so the numbers are not cut off."}{" "}
            Compare years with each other rather than with other tools. With a NASA token the exact yearly files are used.
          </p>
        )}
      </div>
    </>
  );
}

function CountryMaps({ report, geometry }: { report: NightLightsReport; geometry: CountryGeometry }) {
  const name = report.country_name || "the country";
  const box = report.bbox as Box;
  const panels = report.maps.first.period === report.maps.last.period ? [report.maps.last] : [report.maps.first, report.maps.last];
  return (
    <div className={styles.card}>
      <h2>Night lights of {name}, {report.maps.last.period}</h2>
      <p className={styles.note}>
        Picture from {panels.map((p) => p.period).join(" and ")} (yearly NASA Black Marble values). Only {name} is
        drawn; zoom with the mouse wheel or + / −.
        {report.pixel_km ? ` Each square is about ${report.pixel_km} km wide.` : ""}
      </p>
      <div className={`${styles.maps} ${styles.countryMaps}`}>
        {panels.map((p) => (
          <figure key={p.period}>
            <CountryLightsMap geometry={geometry} box={box} png={p.png} label={`Night lights of ${name} in ${p.period}`} />
            <figcaption>{name}, {p.period}</figcaption>
          </figure>
        ))}
      </div>
      {report.legend && (
        <div className={styles.legend} aria-label={`Brightness colour scale in ${report.unit}`}>
          <span>Brightness (darker → brighter):</span>
          {report.legend.map((stop) => (
            <span key={stop.value} className={styles.legendStop}>
              <i style={{ background: stop.color }} aria-hidden="true" />
              {stop.value}
            </span>
          ))}
          <span>· grey = no valid data</span>
        </div>
      )}
      <p className={styles.note}>{report.credit}</p>
    </div>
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
          : "This map is real: NASA's Black Marble night-lights picture. The dashed blue box is your area. Zoom with the mouse wheel or + / −."}
      </p>
      <div className={styles.maps}>
        {panels.map((p) => (
          <figure key={p.key}>
            <NightLightsMap bbox={box} freeMap={freeMap} year={p.year} overlay={p.overlay} label={p.title} />
            <figcaption>{p.title}</figcaption>
          </figure>
        ))}
      </div>
      {measured && report.legend ? (
        <div className={styles.legend} aria-label={`Brightness colour scale in ${report.unit}`}>
          <span>Brightness (darker → brighter):</span>
          {report.legend.map((stop) => (
            <span key={stop.value} className={styles.legendStop}>
              <i style={{ background: stop.color }} aria-hidden="true" />
              {stop.value}
            </span>
          ))}
          <span>· grey = no valid data</span>
        </div>
      ) : (
        <div className={styles.legend}>
          <span>Dark</span><span className={measured ? styles.ramp : styles.rampNasa} aria-hidden="true" /><span>Bright city lights</span>
          {measured && <span>· grey = no valid data</span>}
        </div>
      )}
      {measured && report.maps.growth && report.growth && (
        <div className={styles.growth}>
          <h3>What changed: {report.growth.from} → {report.growth.to}</h3>
          {/* eslint-disable-next-line @next/next/no-img-element -- data-URI picture made by the API */}
          <img
            src={`data:image/png;base64,${report.maps.growth.png}`}
            alt={`Map of where night lights got brighter or dimmer between ${report.growth.from} and ${report.growth.to}`}
            width={1920}
            height={1920}
          />
          <div className={styles.legend}>
            <span className={styles.legendStop}><i style={{ background: "#c82828" }} aria-hidden="true" />Dimmer</span>
            <span className={styles.legendStop}><i style={{ background: "#1e1e24" }} aria-hidden="true" />No change</span>
            <span className={styles.legendStop}><i style={{ background: "#28be50" }} aria-hidden="true" />Brighter</span>
            {report.source === "nasa_free" && (
              <span className={styles.legendStop}><i style={{ background: "#96a0be" }} aria-hidden="true" />Too bright to compare (at the free-mode cap)</span>
            )}
            <span>(full colour = {report.growth.colour_scale_pct}% change or more)</span>
          </div>
          {report.growth.newly_lit_km2 !== null && (
            <p className={styles.note}>
              Newly lit ground (dark in {report.growth.from}, lit in {report.growth.to}): about{" "}
              {Math.round(report.growth.newly_lit_km2).toLocaleString()} km².
            </p>
          )}
        </div>
      )}
      {report?.sample && (
        <p className={styles.note}>
          NASA&apos;s free picture only exists for 2012 and 2016 and has no numbers. The numbers on this page are sample
          data.
        </p>
      )}
      <p className={styles.note}>{freeMap.credit}.</p>
    </div>
  );
}

function NightLightsDetails({ report }: { report: NightLightsReport }) {
  const { capped: cappedParts, rows } = splitCappedParts(report.brightest, report.darkest, report.source === "nasa_free");
  return (
    <>
      <div className={styles.card}>
        <h2>Trend by year{report.sample ? " (sample, not real)" : ""}</h2>
        <TrendChart points={report.series} unit="" label="Average night-time brightness per year" />
        {report.missing_periods.length > 0 && <p className={styles.note}>No NASA file yet for: {report.missing_periods.join(", ")}.</p>}
        <YearTable report={report} />
        {report.monthly.length > 0 && (
          <>
            <h3>Month by month</h3>
            <TrendChart points={report.monthly} unit="" label="Average night-time brightness per month" />
          </>
        )}
      </div>
      <div className={styles.card}>
        <h2>Brightest and darkest parts{report.sample ? " (sample, not real)" : ""}</h2>
        <p className={styles.note}>The area is split into a 4 × 4 grid; each part is named by where it sits.</p>
        {cappedParts.length > 0 && (
          <p className={styles.note}>
            {cappedParts.length === 1 ? "The brightest part" : `The ${cappedParts.length} brightest parts`} (
            {cappedParts.map((p) => p.name.toLowerCase()).join(", ")}) are brighter than the free NASA pictures can
            measure, so their exact brightness and change are not known.
          </p>
        )}
        <table className={styles.table}>
          <thead><tr><th>Part</th><th>Brightness</th><th>Change</th></tr></thead>
          <tbody>
            {rows.map(([kind, p], i) => (
              <tr key={i}><td>{kind}: {p.name}</td><td>{fmt(p.mean)}</td><td>{p.change_pct === null ? "n/a" : `${p.change_pct > 0 ? "+" : ""}${p.change_pct.toFixed(1)}%`}</td></tr>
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

/** Year-by-year comparison: brightness, change from the year before and how much of the area had clear data. */
function YearTable({ report }: { report: NightLightsReport }) {
  if (report.series.length < 2) return null;
  const tag = report.sample ? " (sample, not real)" : "";
  return (
    <>
      <h3>Year by year{tag}</h3>
      <table className={styles.table}>
        <thead>
          <tr><th>Year</th><th>Average brightness</th><th>Change from the year before</th><th>Area with clear data</th></tr>
        </thead>
        <tbody>
          {report.series.map((point, i) => {
            const before = i > 0 ? report.series[i - 1].mean : null;
            const change = before && point.mean !== null && before > 0 ? ((point.mean - before) / before) * 100 : null;
            return (
              <tr key={point.period}>
                <td>{point.period}</td>
                <td>{fmt(point.mean)}</td>
                <td>{change === null ? "–" : `${change > 0 ? "+" : ""}${change.toFixed(1)}%`}</td>
                <td>{Math.round(point.valid_fraction * 100)}%</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className={styles.note}>Years with little clear data (clouds, moonlight, missing passes) are less reliable.</p>
    </>
  );
}
