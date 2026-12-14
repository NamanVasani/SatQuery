"use client";
import "@/app/planet.css";
import { useEffect, useMemo, useState } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import MapRow from "@/components/map-row";
import { CloudRain } from "lucide-react";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import type { MapBox } from "@/components/box-map";

const BoxMap = dynamic(() => import("@/components/box-map"), {
  ssr: false,
  loading: () => <div className="map-loading">Loading map…</div>,
});

type Props = {
  id: string;
  name: string;
  label?: string;
  state: string;
  week: string | null;
  flooded_km2: number | null;
  flooded_percent: number | null;
  radar_date: string | null;
  change_km2: number | null;
  previous_week: string | null;
  sample: boolean;
  problem?: string;
};
type Latest = {
  features: { properties: Props; geometry: { coordinates: number[][][] } }[];
  last_updated: string | null;
  last_run: { status: string; note: string } | null;
  state: "off_season" | "paused" | "quota" | "active";
  season_months: number[];
  quota_blocked_until: string | null;
  weekly_budget: number;
  sample_values: boolean;
  source: string;
  caveats: string[];
  running: { done: number; total: number; reused: number; checking: string[]; started_at: string | null } | null;
};

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const SCALE = [
  { upTo: 0.5, color: "#dbeafe", label: "under 0.5%" },
  { upTo: 2, color: "#93c5fd", label: "0.5–2%" },
  { upTo: 5, color: "#3b82f6", label: "2–5%" },
  { upTo: Infinity, color: "#1e3a8a", label: "5% or more" },
];
const NO_DATA = "#d1d5db";
const colorFor = (p: number | null) => (p === null ? NO_DATA : SCALE.find((s) => p < s.upTo)!.color);

function stateText(data: Latest) {
  const months = data.season_months.map((m) => MONTHS[m - 1]);
  const season = months.length ? `${months[0]} to ${months[months.length - 1]}` : "the monsoon";
  const last = data.last_updated
    ? new Date(data.last_updated).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })
    : "";
  if (data.state === "off_season")
    return last
      ? `Off-season: the weekly check runs from ${season}. Showing the last check, from ${last}.`
      : `Off-season: the weekly check runs from ${season}. No check is stored yet.`;
  if (data.state === "paused") return "The weekly check is switched off by the operator.";
  if (data.state === "quota")
    return `Satellite processing is paused until ${data.quota_blocked_until} (the free Copernicus allowance is used up).`;
  return `The check runs once a week from ${season}.`;
}

export default function MonsoonPage() {
  const { user } = useAuth();
  const [data, setData] = useState<Latest | null>(null);
  const [error, setError] = useState("");
  const [adminNote, setAdminNote] = useState("");

  const load = () =>
    apiFetch(`${API_URL}/api/monsoon/latest`)
      .then(async (r) => {
        const payload = await r.json().catch(() => null);
        if (!r.ok) throw new Error(apiError(payload, "The flood map could not be loaded."));
        setData(payload as Latest);
      })
      .catch((e: Error) => setError(e.message));
  useEffect(() => {
    void load();
  }, []);
  // While a run is going, refresh every 10 seconds so finished districts appear one by one.
  useEffect(() => {
    if (!data?.running) return;
    const timer = window.setTimeout(() => void load(), 10_000);
    return () => window.clearTimeout(timer);
  }, [data]);

  async function runNow() {
    setAdminNote("Starting…");
    const response = await apiFetch(`${API_URL}/api/admin/monsoon/run`, { method: "POST" });
    const payload = (await response.json().catch(() => null)) as { run?: { status: string; note: string } } | null;
    if (!response.ok) return setAdminNote(apiError(payload, "The run could not start."));
    const run = payload?.run;
    setAdminNote(run ? `Run ${run.status.replaceAll("_", " ")}. ${run.note}` : "Run started. Refresh in a few minutes.");
    void load();
  }

  const boxes: MapBox[] = useMemo(
    () =>
      (data?.features ?? []).map(({ properties: p, geometry }) => {
        const ring = geometry.coordinates[0];
        return {
          id: p.id,
          bbox: [ring[0][0], ring[0][1], ring[2][0], ring[2][1]],
          color: colorFor(p.flooded_percent),
          label: `${p.label || p.name}, ${p.state}`,
          detail:
            p.flooded_percent === null
              ? "No check stored yet"
              : `${p.flooded_km2?.toFixed(1)} km² newly flooded (${p.flooded_percent.toFixed(1)}%) · radar ${p.radar_date}`,
        };
      }),
    [data],
  );
  const rows = [...(data?.features ?? [])].sort(
    (a, b) => (b.properties.flooded_km2 ?? -1) - (a.properties.flooded_km2 ?? -1),
  );

  return (
    <section className="module-page planet-page">
      <header className="page-heading">
        <p>Public · Satellite radar</p>
        <h1>Monsoon floods</h1>
        <span>A weekly radar check of flood-prone districts in India. Radar sees through monsoon clouds.</span>
      </header>
      {!user && (
        <p className="planet-meta">
          <span>
            This page is public. <Link href="/login">Sign in</Link> to use the other SatQuery tools.
          </span>
        </p>
      )}
      {error && (
        <p className="api-error" role="alert">
          {error}
        </p>
      )}
      {data && (
        <div className="planet-grid">
          <MapRow
            label="Monsoon flood status"
            side={
              <div className="map-row-controls">
            <h2>
              <CloudRain size={20} />
              Newly flooded land by district
            </h2>
            {data.sample_values && <p className="planet-banner">Sample values for testing: not real satellite measurements.</p>}
            <p className="planet-banner is-info">
              {stateText(data)}
            </p>
            {data.running && (
              <p className="planet-progress-note" aria-live="polite">
                A check is running now: {data.running.done} of {data.running.total} districts done
                {data.running.reused ? ` (${data.running.reused} reused from earlier this week, instant)` : ""}.
                {data.running.checking.length ? ` Checking ${data.running.checking.join(" and ")}.` : ""} Each district
                takes 1 to 5 minutes; this page updates by itself.
              </p>
            )}
            <p className="planet-meta">
              <span>{data.state === "off_season" ? "Last check" : "Last updated"}: {data.last_updated ? new Date(data.last_updated).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "no check stored yet"}</span>
              <span>Weekly budget: {data.weekly_budget} district checks</span>
            </p>
            {data.last_run?.note && <output className="module-note">Last run: {data.last_run.note}</output>}
            <div className="planet-legend">
              {SCALE.map((s) => (
                <span key={s.label}>
                  <i className="planet-swatch" style={{ background: s.color }} />
                  {s.label}
                </span>
              ))}
              <span>
                <i className="planet-swatch" style={{ background: NO_DATA }} />
                No check yet
              </span>
            </div>
              </div>
            }
            map={
              <div className="map-row-mapbox">
            <BoxMap boxes={boxes} bounds={[[7, 68], [30, 97]]} />
              </div>
            }
          />
          <section className="module-card">
            <h2>Districts</h2>
            <table className="planet-table">
              <thead>
                <tr>
                  <th>District</th>
                  <th className="num">Flooded km²</th>
                  <th className="num">%</th>
                  <th className="num">Week change</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(({ properties: p }) => (
                  <tr key={p.id}>
                    <td>
                      <i className="planet-swatch" style={{ background: colorFor(p.flooded_percent) }} />
                      {p.label || p.name}, {p.state}
                      {p.problem && <small className="monsoon-problem">{p.problem}</small>}
                    </td>
                    <td className="num">{p.flooded_km2 === null ? "–" : p.flooded_km2.toFixed(1)}</td>
                    <td className="num">{p.flooded_percent === null ? "–" : `${p.flooded_percent.toFixed(1)}%`}</td>
                    <td className="num">
                      {p.change_km2 === null ? "–" : `${p.change_km2 > 0 ? "+" : ""}${p.change_km2.toFixed(1)} km²`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <h2 style={{ marginTop: 18 }}>Please read</h2>
            <ul className="planet-notes">
              {data.caveats.map((c) => (
                <li key={c}>{c}</li>
              ))}
              <li>District boxes: {data.source}</li>
            </ul>
            {user?.is_admin && (
              <p className="planet-meta">
                <button className="run-button" type="button" onClick={runNow}>
                  Run the flood check now (admin)
                </button>
                {adminNote && <span>{adminNote}</span>}
              </p>
            )}
          </section>
        </div>
      )}
    </section>
  );
}
