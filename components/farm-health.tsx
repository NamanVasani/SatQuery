"use client";
import { askForArea } from "@/lib/area-guard";
import { PreviewPicture, recentWindow, useQuickPreview } from "@/components/preview-picture";
import { notifyOutput } from "@/components/module-jobs";

import { useState, useEffect, useRef } from "react";
import { AskedNote, askBox, useAskHandoff } from "@/components/ask-handoff";
import ReadyPlaces, { LiveNote, OwnPlaceCheck, RunError, useReadyOnly } from "@/components/ready-places";
import RunProgress from "@/components/run-progress";
import { ScanSearch, Sprout } from "lucide-react";
import { Button } from "@/components/ui/button";
import BoxPicker from "@/components/box-picker";
import type { FieldBox } from "@/components/field-map";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { useSatQuery } from "@/components/satquery-provider";
import { farmTrend } from "@/lib/result-summary";
import "@/app/farm-flood.css";

type Point = {
  month: string;
  status: "ok" | "too_cloudy" | "no_scene" | "not_processed";
  date: string | null;
  ndvi_mean?: number;
  ndmi_mean?: number;
  score?: number;
  clear_share?: number;
};
type FarmResult = {
  bbox: FieldBox;
  score: number;
  score_label: string;
  latest_date: string;
  latest_ndvi: number;
  latest_ndmi: number;
  timeline: Point[];
  patch_map_png: string;
  patch_shares: { healthy: number; weak: number; dry: number; bare?: number };
  notes: string[];
  limitations: string[];
  pixel_size_m?: number;
  area_mode?: boolean;
  noun?: string;
  farmland_note?: string | null;
};

const SIZES = [
  { label: "Small field (150 m)", metres: 150 },
  { label: "Field (300 m)", metres: 300 },
  { label: "Large field (600 m)", metres: 600 },
  { label: "Farm block (1 km)", metres: 1000 },
  { label: "Several fields (1.5 km)", metres: 1500 },
  { label: "Village farmland (2 km)", metres: 2000 },
  { label: "Farming area (5 km)", metres: 5000 },
  { label: "Farming area (10 km)", metres: 10000 },
  { label: "Farming district (20 km)", metres: 20000 },
  { label: "Farming district (30 km)", metres: 30000 },
];

const STATUS_TEXT: Record<Point["status"], string> = {
  ok: "",
  too_cloudy: "Too cloudy",
  no_scene: "No clear picture",
  not_processed: "Not checked",
};

function monthName(month: string) {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, 15)).toLocaleString("en-GB", { month: "short", timeZone: "UTC" });
}

/** NDVI (solid green) and NDMI (dashed blue) per month on one 0-1 style index scale; gaps for missing months. */
function SeasonChart({ timeline }: { timeline: Point[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 640;
  const H = 260;
  const pad = { l: 48, r: 64, t: 16, b: 40 };
  const min = -0.2;
  const max = 1;
  const x = (i: number) => pad.l + (timeline.length === 1 ? 0.5 : i / (timeline.length - 1)) * (W - pad.l - pad.r);
  const y = (v: number) => pad.t + ((max - v) / (max - min)) * (H - pad.t - pad.b);
  const series = [
    { key: "ndvi_mean" as const, name: "Greenness", color: "#15803d", dash: undefined },
    { key: "ndmi_mean" as const, name: "Leaf moisture", color: "#2563eb", dash: "6 5" },
  ];
  const path = (key: "ndvi_mean" | "ndmi_mean") => {
    let d = "";
    let open = false;
    timeline.forEach((p, i) => {
      const v = p[key];
      if (p.status !== "ok" || v === undefined) {
        open = false;
        return;
      }
      d += `${open ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      open = true;
    });
    return d;
  };
  const lastOk = timeline.map((p, i) => [p, i] as const).filter(([p]) => p.status === "ok").at(-1);
  return (
    <figure className="season-chart">
      <div className="chart-legend" aria-hidden="true">
        {series.map((s) => (
          <span key={s.key}>
            <svg width="28" height="10">
              <line x1="0" y1="5" x2="28" y2="5" stroke={s.color} strokeWidth="2" strokeDasharray={s.dash} />
            </svg>
            {s.name}
          </span>
        ))}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} aria-labelledby="season-chart-title">
        <title id="season-chart-title">Field greenness and leaf moisture by month</title>
        {[0, 0.25, 0.5, 0.75, 1].map((v) => (
          <g key={v}>
            <line x1={pad.l} x2={W - pad.r} y1={y(v)} y2={y(v)} stroke="var(--sq-border)" strokeWidth="1" />
            <text x={pad.l - 8} y={y(v) + 5} textAnchor="end" className="chart-axis">
              {v.toFixed(2)}
            </text>
          </g>
        ))}
        {timeline.map((p, i) => (
          <g key={p.month}>
            <text x={x(i)} y={H - 14} textAnchor="middle" className="chart-axis">
              {monthName(p.month)}
            </text>
            {p.status !== "ok" && (
              <text x={x(i)} y={y(0.1)} textAnchor="middle" className="chart-gap">
                {p.status === "too_cloudy" ? "cloud" : "—"}
              </text>
            )}
          </g>
        ))}
        {series.map((s) => (
          <g key={s.key}>
            <path d={path(s.key)} fill="none" stroke={s.color} strokeWidth="2" strokeDasharray={s.dash} />
            {timeline.map((p, i) =>
              p.status === "ok" && p[s.key] !== undefined ? (
                <circle key={p.month} cx={x(i)} cy={y(p[s.key]!)} r={5} fill={s.color} stroke="#fff" strokeWidth="2" />
              ) : null,
            )}
          </g>
        ))}
        {lastOk &&
          series.map((s) => (
            <text key={s.key} x={x(lastOk[1]) + 10} y={y(lastOk[0][s.key]!) + 5} className="chart-label">
              {lastOk[0][s.key]!.toFixed(2)}
            </text>
          ))}
        {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={pad.t} y2={H - pad.b} stroke="#61758f" strokeWidth="1" />}
        {timeline.map((p, i) => (
          <rect
            key={p.month}
            x={x(i) - (W - pad.l - pad.r) / Math.max(2, timeline.length) / 2}
            y={pad.t}
            width={(W - pad.l - pad.r) / Math.max(2, timeline.length)}
            height={H - pad.t - pad.b}
            fill="transparent"
            onMouseEnter={() => setHover(i)}
            onMouseLeave={() => setHover(null)}
            onClick={() => setHover(i)}
          />
        ))}
      </svg>
      {hover !== null && (
        <p className="chart-tooltip" aria-live="polite">
          <b>{monthName(timeline[hover].month)}</b>
          {timeline[hover].status === "ok"
            ? ` · ${timeline[hover].date} · NDVI ${timeline[hover].ndvi_mean?.toFixed(2)} · NDMI ${timeline[hover].ndmi_mean?.toFixed(2)} · score ${timeline[hover].score}`
            : ` · ${STATUS_TEXT[timeline[hover].status]}`}
        </p>
      )}
    </figure>
  );
}

/** 0-100 score on a coloured bar, with the trend from the first to the latest clear month. */
function ScoreMeter({ score, label, date, timeline }: { score: number; label: string; date: string; timeline: Point[] }) {
  const trend = farmTrend(timeline);
  const arrow = trend?.direction === "improving" ? "▲" : trend?.direction === "declining" ? "▼" : "▶";
  return (
    <div className={`score-meter score-${label.toLowerCase()}`}>
      <div className="score-meter-head">
        <div>
          <span>Crop health score</span>
          <strong>{score}<small>/100</small></strong>
          <em>{label} · latest clear picture {date}</em>
        </div>
        {trend && (
          <p className={`score-trend trend-${trend.direction}`}>
            <b>{arrow} {trend.direction === "steady" ? "Steady" : trend.direction === "improving" ? "Improving" : "Declining"}</b>
            <span>{trend.delta > 0 ? "+" : ""}{trend.delta} points since {monthName(trend.fromMonth)}</span>
          </p>
        )}
      </div>
      <div className="score-bar" aria-hidden="true">
        <i style={{ left: `${Math.min(100, Math.max(0, score))}%` }} />
      </div>
      <div className="score-bar-scale" aria-hidden="true"><span>Low (below 45)</span><span>Fair</span><span>Good (70+)</span></div>
    </div>
  );
}

export default function FarmHealth() {
  const { saveExtraReport, selectedOption } = useSatQuery();
  const readyOnly = useReadyOnly("/farm");
  const [box, setBox] = useState<FieldBox | null>(null);
  // 12 months by default: it always holds the main growing season, wherever the field is.
  const [months, setMonths] = useState(12);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const quick = useQuickPreview();
  const [result, setResult] = useState<FarmResult | null>(null);
  const run = async () => {
    if (!box) return askForArea("Select your area on the map first: click inside your country on the map to put a square there, then press the button again.");
    if (!box || busy) return;
    setBusy(true);
    setError("");
    try {
      const [west, south, east, north] = box;
      quick.start("/api/satellite/image", { west, south, east, north, country: selectedOption?.country || undefined, ...recentWindow(45), max_cloud_cover: 40 });
      const response = await apiFetch(`${API_URL}/api/analysis/farm-health`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ west, south, east, north, months, country: selectedOption?.country || undefined }),
        signal: AbortSignal.timeout(600_000),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiError(body, "The field check could not be completed. Please try again."));
      const farm = body as FarmResult;
      setResult(farm); notifyOutput("/farm");
      void saveExtraReport({
        module: "Farm health",
        box,
        question: `How healthy is this field over the last ${months} months?`,
        answer: `Field health score ${farm.score}/100 (${farm.score_label}) on ${farm.latest_date}.`,
        details: [
          `Healthy ${Math.round(farm.patch_shares.healthy * 100)}%, weak ${Math.round(farm.patch_shares.weak * 100)}%, dry ${Math.round(farm.patch_shares.dry * 100)}%${farm.patch_shares.bare !== undefined ? `, bare ${Math.round(farm.patch_shares.bare * 100)}%` : ""} of the field.`,
          ...farm.notes,
        ],
        limitations: farm.limitations,
        images: { "Field health map": farm.patch_map_png },
      }).catch(() => setError("The result is shown, but it could not be saved to Reports."));
    } catch (problem) {
      setError(
        problem instanceof Error && problem.name !== "TimeoutError"
          ? problem.message
          : "The satellite service took too long. Please try again.",
      ); notifyOutput("/farm", false, problem instanceof Error ? problem.message : "");;
    } finally {
      setBusy(false);
      quick.clear();
    }
  };
  const pct = (v: number) => `${(v * 100).toFixed(0)}%`;
  const [autoRun, setAutoRun] = useState(0);
  // A ready place was picked: the map zooms to it.
  const [focus, setFocus] = useState(false);
  const asked = useAskHandoff("/farm", (a) => {
    setBox(askBox(a.plan.place, 1_000, 0.3));
    setResult(null);
    setAutoRun((n) => n + 1);
  });
  // Ask SatQuery handed over a place: run once the new box is on screen.
  const autoRunFn = useRef(run);
  useEffect(() => {
    autoRunFn.current = run;
  });
  useEffect(() => {
    if (autoRun) void autoRunFn.current();
  }, [autoRun]);

  return (
    <section className="module-page farm-flood-page">
      <header className="page-heading">
        <p>Farms & crops</p>
        <h1>Field health</h1>
        <span>{readyOnly ? "Pick a ready place and see" : "Choose your country, click your field on the map, and see"} how green and well-watered the crop has been this season, month by month.</span>
      </header>
      <AskedNote asked={asked} />
      <ReadyPlaces
        page="/farm"
        busy={busy}
        onPick={(ready) => {
          setBox([...ready.box!]);
          setMonths(ready.months ?? 12);
          setFocus(true);
          setResult(null);
          setAutoRun((n) => n + 1);
        }}
      />
      <div className="farm-flood-grid">
        <BoxPicker
          box={box}
          focusBox={asked || focus ? box : null}
          setBox={(next) => {
            setFocus(false);
            setBox(next);
            setResult(null);
          }}
          sizes={SIZES}
          defaultSize={1000}
          maxDegrees={0.3}
          noun="field"
          overlay={result ? { png: result.patch_map_png, bbox: result.bbox } : null}
          disabled={busy}
          readyOnly={readyOnly}
          smallBoxNote={false}
          mapExtra={result && (
          <div className="map-legend">
            <span><i style={{ background: "rgba(34,160,80,.6)" }} /> Healthy</span>
            <span><i style={{ background: "#dc2626" }} /> Weak greenness</span>
            <span><i style={{ background: "#f59e0b" }} /> Dry leaves</span>
            <span><i style={{ background: "#7f1d1d" }} /> Weak and dry</span>
            {(result.patch_shares.bare ?? 0) > 0 && <span><i style={{ background: "rgba(120,113,108,.8)" }} /> Bare / no crop</span>}
          </div>
        )}
        />
        <section className="module-card farm-flood-run">
          <h2>2. Season and check</h2>
          <OwnPlaceCheck page="/farm" busy={busy}>
          <div className="box-picker-row">
            <label className="box-size">
              <span>Season length</span>
              <select value={months} onChange={(event) => setMonths(Number(event.target.value))} disabled={busy}>
                {[3, 6, 9, 12].map((m) => (
                  <option key={m} value={m}>
                    Last {m} months
                  </option>
                ))}
              </select>
            </label>
          </div>
          <Button className="run-button" onClick={() => void run()} disabled={busy}>
            {busy ? (
              <>
                <ScanSearch className="animate-pulse" /> Checking each month…
              </>
            ) : (
              <>
                <Sprout /> Check crop health
              </>
            )}
          </Button>
          <p className="module-note">
            Uses the clearest satellite picture of each month. For boxes over about 2.5 km only farmland is measured
            (towns, forest and water are left out).
          </p>
          <LiveNote>Live check, usually under a minute.</LiveNote>
          </OwnPlaceCheck>
          <RunError message={error} />
        </section>
        <section className="module-card" aria-label="Farm health result">
          <h2>3. Crop health</h2>
          {!result && busy ? (
            <>
              <RunProgress
                mode="farm"
                box={box}
                steps={[
                  { label: "Find the clearest satellite picture of each month", done: false },
                  { label: "Measure greenness and leaf moisture in every clear pixel", done: false },
                  { label: "Find weak and dry patches and make the Full HD map", done: false },
                ]}
              />
              {quick.src && <PreviewPicture src={quick.src} alt="Your field" />}
            </>
          ) : !result ? (
            <p className="module-note">{readyOnly ? "Pick a ready place. Its saved result appears here." : "Mark your field and press “Check crop health”. The result appears here."}</p>
          ) : (
            <>
              <ScoreMeter score={result.score} label={result.score_label} date={result.latest_date} timeline={result.timeline} />
              <div className="stat-row">
                {(result.patch_shares.bare ?? 0) > 0 && (
                  <div className="stat-tile">
                    <span>Bare / no crop</span>
                    <strong>{pct(result.patch_shares.bare ?? 0)}</strong>
                    <small>of the {result.area_mode ? "farmland" : "field"}</small>
                  </div>
                )}
                <div className="stat-tile">
                  <span>Healthy</span>
                  <strong>{pct(result.patch_shares.healthy)}</strong>
                  <small>of the {result.area_mode ? "farmland" : "field"}</small>
                </div>
                <div className="stat-tile">
                  <span>Weak patches</span>
                  <strong>{pct(result.patch_shares.weak)}</strong>
                  <small>of the {result.area_mode ? "farmland" : "field"}</small>
                </div>
                <div className="stat-tile">
                  <span>Dry patches</span>
                  <strong>{pct(result.patch_shares.dry)}</strong>
                  <small>of the {result.area_mode ? "farmland" : "field"}</small>
                </div>
              </div>
              {result.farmland_note && <p className="module-note">{result.farmland_note}</p>}
              <SeasonChart timeline={result.timeline} />
              <h3>What this means</h3>
              <ul className="advice-list">
                {result.notes.map((note) => (
                  <li key={note}>{note}</li>
                ))}
              </ul>
              <details className="data-table">
                <summary>Month-by-month table</summary>
                <table>
                  <thead>
                    <tr>
                      <th>Month</th>
                      <th>Picture</th>
                      <th>NDVI</th>
                      <th>NDMI</th>
                      <th>Score</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.timeline.map((p) => (
                      <tr key={p.month}>
                        <td>{p.month}</td>
                        <td>{p.status === "ok" ? p.date : STATUS_TEXT[p.status]}</td>
                        <td>{p.ndvi_mean?.toFixed(2) ?? "—"}</td>
                        <td>{p.ndmi_mean?.toFixed(2) ?? "—"}</td>
                        <td>{p.score ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </details>
              <h3>How reliable is it?</h3>
              <p className="module-note">
                Greenness and leaf moisture are measured directly from Sentinel-2 pictures (
                {result.pixel_size_m ?? 10} m pixels), so the curve is reliable where the sky was clear. The cloud filter
                misses some thin cloud and haze, which shows as a sudden one-month dip. The 0-100 score is a rule of
                thumb, not a yield forecast: it has not been checked against harvests.
              </p>
              <h3>Please keep in mind</h3>
              <ul className="caveat-list">
                {result.limitations.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </>
          )}
        </section>
      </div>
    </section>
  );
}
