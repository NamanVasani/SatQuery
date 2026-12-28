"use client";
import { notifyOutput } from "@/components/module-jobs";
import { useEffect, useMemo, useState, useRef } from "react";
import { AskedNote, useAskHandoff } from "@/components/ask-handoff";
import ReadyPlaces, { ReadyOnlyNote, RunError, useReadyOnly } from "@/components/ready-places";
import dynamic from "next/dynamic";
import type { Geometry } from "geojson";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { useSatQuery } from "@/components/satquery-provider";
import { ATLAS_COLORS, type AtlasRegion } from "@/components/crop-atlas-map";

const CropAtlasMap = dynamic(() => import("@/components/crop-atlas-map"), {
  ssr: false,
  loading: () => <div className="map-loading">Loading map…</div>,
});

type Crop = { key: string; label: string; has_suitability: boolean; has_production: boolean; note: string };
type Country = { iso3: string; name: string; districts: boolean };
type Source = { name: string; year: string; licence: string; url: string };
type Region = AtlasRegion & { land_km2: number; production_t: number | null; share: number; density: number };
type Result = {
  crop: Crop;
  country: { iso3: string; name: string; has_districts: boolean };
  summary: string;
  total_area_ha: number;
  states: Region[];
  districts: Region[];
  counts: { states_grown: number; states_suitable: number; districts_grown: number; districts_suitable: number };
  sources: Record<string, Source>;
  caveats: string[];
  fine?: FineMap | null;
  trend?: Trend | null;
};
type Trend = {
  rows: { year: number; area_ha: number | null; production_t: number | null; yield_t_ha: number | null }[];
  first_year: number;
  last_year: number;
  area_change_percent: number | null;
  production_change_percent: number | null;
  yield_change_percent: number | null;
  fao_items: string[];
  source: string;
};
type FineMap = {
  png: string;
  width: number;
  height: number;
  cell_km: number;
  unit: string;
  legend: { value: number; color: string }[];
  squares_with_crop: number;
  approx_area_km2_with_crop: number;
  source: string;
};
type Shape = { id: number; g: Geometry };

// Lakh grouping (19,06,763) only for India; other countries read 1,906,763.
const localeFor = (iso3: string) => (!iso3 || iso3 === "IND" ? "en-IN" : "en-US");
const fmt = (v: number, locale = "en-IN") => Math.round(v).toLocaleString(locale);
const STATUS_TEXT = { grown: "Grown now", suitable: "Suitable, little grown", little: "Little / none" } as const;

async function getJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await apiFetch(url, init);
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(apiError(body, "Request failed."));
  return body as T;
}

const signed = (v: number | null) => (v === null ? "not known" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);

function big(v: number) {
  if (v >= 1e9) return `${(v / 1e9).toFixed(1)} billion`;
  if (v >= 1e6) return `${(v / 1e6).toFixed(1)} million`;
  if (v >= 1e3) return `${(v / 1e3).toFixed(0)} thousand`;
  return fmt(v);
}

/** Simple yearly line chart (real FAOSTAT values only; missing years leave a gap). */
function TrendLine({ title, unit, points, color }: { title: string; unit: string; points: { year: number; v: number | null }[]; color: string }) {
  const known = points.filter((p) => p.v !== null) as { year: number; v: number }[];
  if (known.length < 2) return null;
  const W = 560, H = 200, P = 8;
  const y0 = points[0].year, y1 = points[points.length - 1].year;
  const max = Math.max(...known.map((p) => p.v)) * 1.08;
  const x = (year: number) => P + ((year - y0) / Math.max(1, y1 - y0)) * (W - 2 * P);
  const y = (v: number) => P + (1 - v / max) * (H - 2 * P);
  let d = "";
  let pen = false;
  for (const p of points) {
    if (p.v === null) { pen = false; continue; }
    d += `${pen ? "L" : "M"}${x(p.year).toFixed(1)},${y(p.v).toFixed(1)} `;
    pen = true;
  }
  const top = known.reduce((a, b) => (b.v > a.v ? b : a));
  const first = known[0], last = known[known.length - 1];
  // Text is plain HTML (not inside the SVG) so it stays 16px on phones.
  return (
    <figure className="atlas-trend-chart">
      <figcaption>{title}</figcaption>
      <p className="atlas-trend-values">
        {first.year}: {big(first.v)} {unit} · {last.year}: {big(last.v)} {unit} · highest {big(top.v)} ({top.year})
      </p>
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-label={`${title} per year, ${first.year} to ${last.year}`}>
        <line x1={P} y1={H - P} x2={W - P} y2={H - P} stroke="#94a3b8" />
        <line x1={P} y1={y(top.v)} x2={W - P} y2={y(top.v)} stroke="#cbd5e1" strokeDasharray="4 4" />
        <path d={d} fill="none" stroke={color} strokeWidth="3" vectorEffect="non-scaling-stroke" />
      </svg>
      <div className="atlas-trend-years" aria-hidden="true">
        <span>{y0}</span>
        <span>{Math.round((y0 + y1) / 2)}</span>
        <span>{y1}</span>
      </div>
      <p className="atlas-note">Line starts at zero at the bottom; the dashed line marks the highest year.</p>
    </figure>
  );
}

const COMPARE_MAX = 4;

function StatusBadge({ status }: { status: Region["status"] }) {
  return (
    <span className={`atlas-badge atlas-${status}`}>
      <i style={{ background: ATLAS_COLORS[status] }} />
      {STATUS_TEXT[status]}
    </span>
  );
}

export default function CropAtlas() {
  const { saveExtraReport } = useSatQuery();
  const readyOnly = useReadyOnly("/crop-atlas");
  const [crops, setCrops] = useState<Crop[]>([]);
  const [countries, setCountries] = useState<Country[]>([]);
  const [crop, setCrop] = useState("sugarcane");
  const [country, setCountry] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [autoRun, setAutoRun] = useState(0);
  const asked = useAskHandoff("/crop-atlas", (a) => {
    if (a.plan.crop) setCrop(a.plan.crop);
    if (a.plan.place?.country) setCountry(a.plan.place.country);
    setResult(null);
    setAutoRun((n) => n + 1);
  });
  const [level, setLevel] = useState<"adm1" | "adm2">("adm2");
  const [shapes, setShapes] = useState<Record<string, Shape[]>>({});
  const [showAll, setShowAll] = useState(false);
  const [compare, setCompare] = useState<number[]>([]);
  const [compareLevel, setCompareLevel] = useState<"adm1" | "adm2">("adm1");

  useEffect(() => {
    getJson<{ crops: Crop[]; countries: Country[] }>(`${API_URL}/api/crop-atlas/options`)
      .then((body) => {
        setCrops(body.crops);
        setCountries(body.countries);
      })
      .catch((err: Error) => setError(err.message));
  }, []);

  async function loadShapes(iso3: string, lvl: "adm1" | "adm2") {
    const key = `${iso3}_${lvl}`;
    if (shapes[key]) return;
    const body = await getJson<Shape[]>(`${API_URL}/api/crop-atlas/geo/${iso3}/${lvl}`);
    setShapes((prev) => ({ ...prev, [key]: body }));
  }

  async function analyse(event?: { preventDefault: () => void }) {
    event?.preventDefault();
    if (!country) {
      setError("Choose a country first.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const body = await getJson<Result>(`${API_URL}/api/crop-atlas/analyse`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ crop, country }),
      });
      const lvl = body.country.has_districts ? level : "adm1";
      await loadShapes(body.country.iso3, "adm1");
      if (lvl === "adm2") await loadShapes(body.country.iso3, "adm2");
      setLevel(lvl);
      setResult(body); notifyOutput("/crop-atlas");
      void saveExtraReport({
        module: "Crop map",
        area: body.country.name,
        question: `Where is ${body.crop.label} grown in ${body.country.name}?`,
        answer: body.summary,
        details: body.states.slice(0, 10).map((s) => `${s.name}: ${fmt(s.area_ha, localeFor(body.country.iso3))} ha`),
        limitations: body.caveats,
        credits: Object.values(body.sources).map((s) => `${s.name} (${s.year}), ${s.licence}`),
        images: body.fine ? { "Crop map": body.fine.png } : {},
      }).catch(() => setError("The result is shown, but it could not be saved to Reports."));
      setShowAll(false);
      setCompareLevel("adm1");
      // Start the comparison with the two biggest growers, so it is useful straight away.
      setCompare(body.states.slice(0, 2).map((s) => s.id));
    } catch (err) {
      setError((err as Error).message); notifyOutput("/crop-atlas", false, err instanceof Error ? err.message : "");;
    } finally {
      setBusy(false);
    }
  }

  async function switchLevel(lvl: "adm1" | "adm2") {
    if (!result) return;
    try {
      await loadShapes(result.country.iso3, lvl);
      setLevel(lvl);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const iso = result?.country.iso3 ?? "";
  const numberLocale = localeFor(iso);
  const num = (v: number) => fmt(v, numberLocale);
  const mapRegions = result ? (level === "adm2" ? result.districts : result.states) : [];
  const unitName = result?.country.has_districts ? "State" : "State / province";
  const grownStates = useMemo(() => result?.states.filter((s) => s.status === "grown") ?? [], [result]);
  const suitableStates = useMemo(
    () => result?.states.filter((s) => s.status === "suitable").sort((a, b) => (b.suitable_share ?? 0) - (a.suitable_share ?? 0)) ?? [],
    [result],
  );
  const grownDistricts = useMemo(() => result?.districts.filter((d) => d.status === "grown") ?? [], [result]);
  const suitableDistricts = useMemo(
    () =>
      result?.districts.filter((d) => d.status === "suitable").sort((a, b) => (b.suitable_share ?? 0) - (a.suitable_share ?? 0)) ?? [],
    [result],
  );
  const selectedCrop = crops.find((c) => c.key === crop);
  const comparePool = useMemo(() => (result ? (compareLevel === "adm2" ? result.districts : result.states) : []), [result, compareLevel]);
  const ranked = useMemo(() => new Map(comparePool.map((r, i) => [r.id, i + 1])), [comparePool]);
  const compared = compare.map((id) => comparePool.find((r) => r.id === id)).filter(Boolean) as Region[];
  const compareMax = Math.max(1, ...compared.map((r) => r.area_ha));

  // Ask SatQuery handed over a crop and a country: analyse once they are picked.
  const autoRunFn = useRef(analyse);
  useEffect(() => {
    autoRunFn.current = analyse;
  });
  useEffect(() => {
    if (autoRun) void autoRunFn.current();
  }, [autoRun]);

  return (
    <>
    <AskedNote asked={asked} />
    <ReadyPlaces
      page="/crop-atlas"
      busy={busy}
      onPick={(ready) => {
        setCrop(ready.crop ?? "");
        setCountry(ready.iso3);
        setResult(null);
        setAutoRun((n) => n + 1);
      }}
    />
    <div className="atlas layout-a-grid">
      {readyOnly ? (
        <section className="module-card">
          <ReadyOnlyNote page="/crop-atlas" busy={busy} reason="Other crops and countries need the full version of SatQuery." />
          <RunError message={error} className="crop-error" />
        </section>
      ) : (
      <form className="module-card atlas-form" onSubmit={analyse}>
        <label className="atlas-field">
          Crop
          <select value={crop} onChange={(e) => setCrop(e.target.value)} aria-label="Crop">
            {crops.map((c) => (
              <option key={c.key} value={c.key}>{c.label}</option>
            ))}
          </select>
        </label>
        <label className="atlas-field">
          Country
          <select value={country} onChange={(e) => { setCountry(e.target.value); setError(""); }} aria-label="Country">
            <option value="" disabled>Choose a country</option>
            {countries.map((c) => (
              <option key={c.iso3} value={c.iso3}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        <button className="run-button" type="submit" disabled={busy || crops.length === 0}>
          {busy ? "Analysing…" : "Analyse"}
        </button>
        {selectedCrop?.note && <p className="atlas-note">{selectedCrop.note}</p>}
        {country && countries.find((c) => c.iso3 === country)?.districts && (
          <p className="atlas-note">This country also has district lists (free district shapes and statistics exist for it).</p>
        )}
        <RunError message={error} className="crop-error" />
      </form>
      )}

      <div className="layout-a-result">
      {!result && (
        <section className="module-card">
          <h2>Result</h2>
          <div className="module-empty">
            <p>{busy ? "Analysing…" : "Your result will appear here."}</p>
            <span className="atlas-empty">{readyOnly ? "Pick a ready place." : "Pick a crop and a country, then press Analyse."} The map shows where it is grown now and where it could grow.</span>
          </div>
        </section>
      )}

      {result && (
        <>
          <section className="module-card atlas-summary" aria-live="polite">
            <h2>
              {result.crop.label} in {result.country.name}
            </h2>
            <p className="atlas-summary-text">{result.summary}</p>
            <p>
              Total area about <b>{num(result.total_area_ha)} ha</b>. Grown now in <b>{result.counts.states_grown}</b>{" "}
              {unitName.toLowerCase()}s
              {result.country.has_districts && <> and <b>{result.counts.districts_grown}</b> districts</>}
              {result.crop.has_suitability && (
                <>
                  ; suitable but little grown in <b>{result.counts.states_suitable}</b> {unitName.toLowerCase()}s
                  {result.country.has_districts && <> and <b>{result.counts.districts_suitable}</b> districts</>}
                </>
              )}
              .
            </p>
          </section>

          <section className="module-card atlas-map-card">
            <div className="atlas-map-head">
              <ul className="atlas-legend">
                <li><i style={{ background: ATLAS_COLORS.grown }} /> Grown now</li>
                {result.crop.has_suitability && (
                  <li><i style={{ background: ATLAS_COLORS.suitable }} /> Suitable, little grown today</li>
                )}
                <li><i style={{ background: "#eef1f4", border: "1px solid #94a3b8" }} /> Little or none</li>
                <li><i className="atlas-dot" /> Circle size = area grown</li>
              </ul>
              {result.country.has_districts && (
                <fieldset className="atlas-level" aria-label="Map detail">
                  <button type="button" className={level === "adm2" ? "active" : ""} onClick={() => switchLevel("adm2")}>Districts</button>
                  <button type="button" className={level === "adm1" ? "active" : ""} onClick={() => switchLevel("adm1")}>States</button>
                </fieldset>
              )}
            </div>
            <CropAtlasMap
              shapes={shapes[`${iso}_${level}`] ?? null}
              outline={level === "adm2" ? shapes[`${iso}_adm1`] ?? null : null}
              regions={mapRegions}
              cropLabel={result.crop.label}
              numberLocale={numberLocale}
            />
          </section>

          {result.fine && (
            <section className="module-card atlas-fine">
              <h2>Detailed map: {result.crop.label} on {result.fine.cell_km} km squares</h2>
              <p className="atlas-note">
                Each small square is about {result.fine.cell_km} × {result.fine.cell_km} km, much finer than a state or province.
                Darker green = more of the ground is this crop. Blank = little or none.
              </p>
              {/* eslint-disable-next-line @next/next/no-img-element -- data-URI picture made by the API */}
              <img
                src={`data:image/png;base64,${result.fine.png}`}
                width={result.fine.width}
                height={result.fine.height}
                alt={`Detailed map of where ${result.crop.label} is grown in ${result.country.name}`}
              />
              <ul className="atlas-fine-legend" aria-label={`Legend: ${result.fine.unit}`}>
                <li className="atlas-fine-legend-title">Hectares of {result.crop.label.toLowerCase()} per km² of ground:</li>
                {result.fine.legend.map((stop, i) => (
                  <li key={stop.value}>
                    <i style={{ background: stop.color }} aria-hidden="true" />
                    {i === result.fine!.legend.length - 1 ? `${stop.value}+` : stop.value}
                  </li>
                ))}
              </ul>
              <p className="atlas-note">Source: {result.fine.source}</p>
            </section>
          )}

          <div className="atlas-tables">
            <section className="module-card">
              <h2>Where it is grown now ({unitName.toLowerCase()}s)</h2>
              <table className="crop-table">
                <thead>
                  <tr>
                    <th>{unitName}</th>
                    <th>Area (ha, ~2020)</th>
                    <th>Share</th>
                    {result.crop.has_production && <th>Production (t, 2010)</th>}
                  </tr>
                </thead>
                <tbody>
                  {grownStates.map((s) => (
                    <tr key={s.id}>
                      <td>{s.name}</td>
                      <td>{num(s.area_ha)}</td>
                      <td>{(s.share * 100).toFixed(1)}%</td>
                      {result.crop.has_production && <td>{s.production_t == null ? "-"  : num(s.production_t)}</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
            {result.crop.has_suitability && (
              <section className="module-card">
                <h2>Could also be grown (suitable, little grown today)</h2>
                {suitableStates.length === 0 ? (
                  <p>No other {unitName.toLowerCase()} has a large suitable area that is not already growing it.</p>
                ) : (
                  <table className="crop-table">
                    <thead>
                      <tr><th>{unitName}</th><th>Land rated suitable</th><th>Grown now (ha)</th></tr>
                    </thead>
                    <tbody>
                      {suitableStates.map((s) => (
                        <tr key={s.id}>
                          <td>{s.name}</td>
                          <td>{Math.round((s.suitable_share ?? 0) * 100)}%</td>
                          <td>{num(s.area_ha)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </section>
            )}
          </div>

          {result.country.has_districts && (
            <section className="module-card">
              <h2>Districts</h2>
              <table className="crop-table">
                <thead>
                  <tr><th>District</th><th>State</th><th>Area (ha, ~2020)</th><th>Status</th></tr>
                </thead>
                <tbody>
                  {(showAll ? grownDistricts : grownDistricts.slice(0, 25)).map((d) => (
                    <tr key={d.id}>
                      <td>{d.name}</td>
                      <td>{d.state}</td>
                      <td>{num(d.area_ha)}</td>
                      <td><StatusBadge status={d.status} /></td>
                    </tr>
                  ))}
                  {showAll &&
                    suitableDistricts.map((d) => (
                      <tr key={d.id}>
                        <td>{d.name}</td>
                        <td>{d.state}</td>
                        <td>{num(d.area_ha)}</td>
                        <td><StatusBadge status={d.status} /></td>
                      </tr>
                    ))}
                </tbody>
              </table>
              {(grownDistricts.length > 25 || suitableDistricts.length > 0) && (
                <button type="button" className="atlas-more" onClick={() => setShowAll(!showAll)}>
                  {showAll
                    ? "Show top 25 only"
                    : `Show all ${grownDistricts.length} growing districts${suitableDistricts.length ? ` and ${suitableDistricts.length} suitable districts` : ""}`}
                </button>
              )}
            </section>
          )}


          <section className="module-card atlas-compare">
            <h2>Compare {compareLevel === "adm2" ? "districts" : unitName.toLowerCase() + "s"} side by side</h2>
            <div className="atlas-compare-controls">
              {result.country.has_districts && (
                <fieldset className="atlas-level" aria-label="Compare level">
                  <button type="button" className={compareLevel === "adm1" ? "active" : ""} onClick={() => { setCompareLevel("adm1"); setCompare(result.states.slice(0, 2).map((s) => s.id)); }}>States</button>
                  <button type="button" className={compareLevel === "adm2" ? "active" : ""} onClick={() => { setCompareLevel("adm2"); setCompare(result.districts.slice(0, 2).map((s) => s.id)); }}>Districts</button>
                </fieldset>
              )}
              <label className="atlas-field">
                Add to comparison (up to {COMPARE_MAX})
                <select
                  value=""
                  disabled={compare.length >= COMPARE_MAX}
                  onChange={(e) => { const id = Number(e.target.value); if (id && !compare.includes(id)) setCompare([...compare, id]); }}
                  aria-label="Add a region to the comparison"
                >
                  <option value="">Choose…</option>
                  {[...comparePool].sort((a, b) => a.name.localeCompare(b.name)).filter((r) => !compare.includes(r.id)).map((r) => (
                    <option key={r.id} value={r.id}>{r.name}{"state" in r && r.state ? `, ${r.state}` : ""}</option>
                  ))}
                </select>
              </label>
            </div>
            {compared.length === 0 ? (
              <p>Pick two or more places to compare.</p>
            ) : (
              <div className="atlas-compare-scroll">
                <table className="crop-table atlas-compare-table">
                  <thead>
                    <tr>
                      <th>Measure</th>
                      {compared.map((r) => (
                        <th key={r.id}>
                          {r.name}
                          <button type="button" className="atlas-remove" aria-label={`Remove ${r.name}`} onClick={() => setCompare(compare.filter((id) => id !== r.id))}>×</button>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    <tr><td>Area grown (ha, ~2020)</td>{compared.map((r) => (
                      <td key={r.id}>
                        {num(r.area_ha)}
                        <span className="atlas-bar" aria-hidden="true"><i style={{ width: `${(r.area_ha / compareMax) * 100}%` }} /></span>
                      </td>))}</tr>
                    <tr><td>Rank in {result.country.name}</td>{compared.map((r) => <td key={r.id}>{ranked.get(r.id)} of {comparePool.length}</td>)}</tr>
                    <tr><td>Share of the country&apos;s {result.crop.label.toLowerCase()} area</td>{compared.map((r) => <td key={r.id}>{(r.share * 100).toFixed(1)}%</td>)}</tr>
                    <tr><td>Share of the land under this crop</td>{compared.map((r) => <td key={r.id}>{(r.density * 100).toFixed(1)}%</td>)}</tr>
                    {result.crop.has_suitability && (
                      <tr><td>Land rated suitable (no irrigation)</td>{compared.map((r) => <td key={r.id}>{r.suitable_share == null ? "-" : `${Math.round(r.suitable_share * 100)}%`}</td>)}</tr>
                    )}
                    {result.crop.has_production && compareLevel === "adm1" && (
                      <tr><td>Production (t, 2010)</td>{compared.map((r) => <td key={r.id}>{r.production_t == null ? "-" : num(r.production_t)}</td>)}</tr>
                    )}
                    <tr><td>Status</td>{compared.map((r) => <td key={r.id}><StatusBadge status={r.status} /></td>)}</tr>
                  </tbody>
                </table>
              </div>
            )}
            <p className="atlas-note">
              Numbers are for one point in time (area about 2020, production 2010). Free yearly numbers per state or district
              are not available as open data, so this comparison has no year-by-year trend.
            </p>
          </section>

          {result.trend ? (
            <section className="module-card atlas-trend">
              <h2>Trend across years: {result.crop.label} in all of {result.country.name}</h2>
              <p className="atlas-summary-text">
                From {result.trend.first_year} to {result.trend.last_year}: area {signed(result.trend.area_change_percent)},
                production {signed(result.trend.production_change_percent)}, yield per hectare {signed(result.trend.yield_change_percent)}.
              </p>
              <div className="atlas-trend-grid">
                <TrendLine title="Area harvested" unit="hectares" color="#15803d" points={result.trend.rows.map((r) => ({ year: r.year, v: r.area_ha }))} />
                <TrendLine title="Production" unit="tonnes" color="#1d4ed8" points={result.trend.rows.map((r) => ({ year: r.year, v: r.production_t }))} />
              </div>
              <p className="atlas-note">
                Whole-country totals reported to FAO ({result.trend.fao_items.join(", ")}). {result.trend.source} Gaps mean FAO has no number for that year.
              </p>
            </section>
          ) : (
            <section className="module-card atlas-trend">
              <h2>Trend across years</h2>
              <p>FAOSTAT has no yearly numbers for {result.crop.label.toLowerCase()} in {result.country.name}, so no trend is shown.</p>
            </section>
          )}

          <section className="module-card">
            <h2>Data sources (free) and honest limits</h2>
            <ul className="crop-caveats">
              {Object.entries(result.sources).map(([k, s]) => (
                <li key={k}>
                  <b>{s.name}</b>, {s.year}. Licence: {s.licence}.{" "}
                  <a href={s.url} target="_blank" rel="noreferrer">{s.url}</a>
                </li>
              ))}
            </ul>
            <ul className="crop-caveats">
              {result.caveats.map((c) => <li key={c}>{c}</li>)}
            </ul>
          </section>
        </>
      )}
      </div>
    </div>
    </>
  );
}
