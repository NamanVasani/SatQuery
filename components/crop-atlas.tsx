"use client";
import { useEffect, useMemo, useState } from "react";
import dynamic from "next/dynamic";
import type { Geometry } from "geojson";
import { API_URL, apiError, apiFetch } from "@/lib/api";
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

const fmt = (v: number) => Math.round(v).toLocaleString("en-IN");
const STATUS_TEXT = { grown: "Grown now", suitable: "Suitable, little grown", little: "Little / none" } as const;

async function getJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await apiFetch(url, init);
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(apiError(body, "Request failed."));
  return body as T;
}

function StatusBadge({ status }: { status: Region["status"] }) {
  return (
    <span className={`atlas-badge atlas-${status}`}>
      <i style={{ background: ATLAS_COLORS[status] }} />
      {STATUS_TEXT[status]}
    </span>
  );
}

export default function CropAtlas() {
  const [crops, setCrops] = useState<Crop[]>([]);
  const [countries, setCountries] = useState<Country[]>([]);
  const [crop, setCrop] = useState("sugarcane");
  const [country, setCountry] = useState("IND");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [level, setLevel] = useState<"adm1" | "adm2">("adm2");
  const [shapes, setShapes] = useState<Record<string, Shape[]>>({});
  const [showAll, setShowAll] = useState(false);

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
      setResult(body);
      setShowAll(false);
    } catch (err) {
      setError((err as Error).message);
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

  return (
    <div className="atlas">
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
          <select value={country} onChange={(e) => setCountry(e.target.value)} aria-label="Country">
            {countries.map((c) => (
              <option key={c.iso3} value={c.iso3}>
                {c.name}
                {c.districts ? " (states + districts)" : " (states / provinces)"}
              </option>
            ))}
          </select>
        </label>
        <button className="run-button" type="submit" disabled={busy || crops.length === 0}>
          {busy ? "Analysing…" : "Analyse"}
        </button>
        {selectedCrop?.note && <p className="atlas-note">{selectedCrop.note}</p>}
        {country !== "IND" && (
          <p className="atlas-note">Outside India we show states / provinces only (no districts in the free global data).</p>
        )}
        {error && <p className="crop-error" role="alert">{error}</p>}
      </form>

      {!result && !busy && (
        <p className="atlas-empty">Pick a crop and a country, then press Analyse. The map shows where it is grown now and where it could grow.</p>
      )}

      {result && (
        <>
          <section className="module-card atlas-summary" aria-live="polite">
            <h2>
              {result.crop.label} in {result.country.name}
            </h2>
            <p className="atlas-summary-text">{result.summary}</p>
            <p>
              Total area about <b>{fmt(result.total_area_ha)} ha</b>. Grown now in <b>{result.counts.states_grown}</b>{" "}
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
            />
          </section>

          {result.fine && (
            <section className="module-card atlas-fine">
              <h2>Detailed map: {result.crop.label} on {result.fine.cell_km} km squares</h2>
              <p className="atlas-note">
                Each small square is about {result.fine.cell_km} × {result.fine.cell_km} km, much finer than a district.
                Darker green = more of the ground is this crop. Blank = little or none.
              </p>
              {/* eslint-disable-next-line @next/next/no-img-element -- data-URI picture made by the API */}
              <img
                src={`data:image/png;base64,${result.fine.png}`}
                width={result.fine.width}
                height={result.fine.height}
                alt={`Detailed map of where ${result.crop.label} is grown in India`}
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
                      <td>{fmt(s.area_ha)}</td>
                      <td>{(s.share * 100).toFixed(1)}%</td>
                      {result.crop.has_production && <td>{s.production_t == null ? "-" : fmt(s.production_t)}</td>}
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
                          <td>{fmt(s.area_ha)}</td>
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
                      <td>{fmt(d.area_ha)}</td>
                      <td><StatusBadge status={d.status} /></td>
                    </tr>
                  ))}
                  {showAll &&
                    suitableDistricts.map((d) => (
                      <tr key={d.id}>
                        <td>{d.name}</td>
                        <td>{d.state}</td>
                        <td>{fmt(d.area_ha)}</td>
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
  );
}
