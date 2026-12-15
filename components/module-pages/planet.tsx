"use client";
import { plainAnswer } from "@/lib/plain-text";
import "@/app/planet.css";
import { useEffect, useMemo, useRef, useState } from "react";
import { AskedNote, useAskHandoff } from "@/components/ask-handoff";
import dynamic from "next/dynamic";
import Link from "next/link";
import { Earth, Send } from "lucide-react";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { notifyOutput } from "@/components/module-jobs";
import type { MapBox } from "@/components/box-map";

const BoxMap = dynamic(() => import("@/components/box-map"), {
  ssr: false,
  loading: () => <div className="map-loading">Loading map…</div>,
});

type Place = { name: string; bbox: number[]; source: string };
type Row = {
  name: string;
  label?: string;
  detail?: "quick" | "full";
  cached?: boolean;
  refining?: boolean;
  place: Place;
  status: "waiting" | "running" | "done" | "failed" | "skipped";
  message: string;
  value_percent?: number;
  km2?: number;
  valid_percent?: number;
  before_date?: string;
  after_date?: string;
};
type Job = {
  id: string;
  status: "queued" | "running" | "done" | "partial" | "stopped" | "cancelled" | "failed";
  plan: { measure: string; metric: "loss" | "gain"; rank: string; before_year: number; after_year: number; notes: string[]; places: Place[] };
  places: Row[];
  ranking: { rank: number; name: string; label?: string; value_percent: number; km2: number; bbox: number[]; detail?: "quick" | "full" }[];
  progress?: string;
  elapsed_seconds?: number;
  summary: string;
  message: string;
  sample_values: boolean;
  question?: string;
};
type Budget = { your_places_left_today: number; your_daily_places: number; max_places_per_question: number; quota_blocked_until: string | null };

const EXAMPLES = [
  "Which of India's 10 biggest cities lost the most greenery since 2020?",
  "Which of the world's 10 biggest cities gained the most built-up land since 2018?",
  "Compare surface water loss in Chennai, Bengaluru and Hyderabad between 2019 and 2024",
];
const LOSS_COLORS = ["#fef3c7", "#fcd34d", "#f59e0b", "#d97706", "#92400e"];
const GAIN_COLORS = ["#dcfce7", "#86efac", "#22c55e", "#15803d", "#14532d"];
const STATUS_TEXT = { waiting: "Waiting", running: "Measuring…", done: "Done", failed: "Could not measure", skipped: "Not analysed" };

function rowState(row: Row) {
  if (row.status === "done" && row.refining) return "Quick estimate ready, adding full detail…";
  if (row.status === "done" && row.cached) return "Done (saved result, instant)";
  if (row.status === "done" && row.detail === "quick") return "Quick estimate";
  if (row.status === "done") return "Done (full detail)";
  return STATUS_TEXT[row.status];
}

function colorFor(value: number, max: number, palette: string[]) {
  if (max <= 0) return palette[0];
  return palette[Math.min(palette.length - 1, Math.floor((value / max) * (palette.length - 0.001)))];
}

export default function PlanetPage() {
  const [question, setQuestion] = useState("");
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [budget, setBudget] = useState<Budget | null>(null);
  const [autoRun, setAutoRun] = useState(0);
  const asked = useAskHandoff("/planet", (a) => {
    setQuestion(a.question);
    setAutoRun((n) => n + 1);
  });
  const autoRunFn = useRef(ask);
  useEffect(() => {
    autoRunFn.current = ask;
  });
  useEffect(() => {
    if (autoRun) void autoRunFn.current();
  }, [autoRun]);
  const timer = useRef<number | undefined>(undefined);

  const loadBudget = () =>
    apiFetch(`${API_URL}/api/planet/budget`)
      .then(async (r) => (r.ok ? ((await r.json()) as Budget) : null))
      .then((b) => b && setBudget(b))
      .catch(() => undefined);
  async function cancel() {
    if (!job) return;
    window.clearTimeout(timer.current);
    try {
      const response = await apiFetch(`${API_URL}/api/planet/jobs/${job.id}/cancel`, { method: "POST" });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiError(payload, "The question could not be cancelled."));
      setJob(payload as Job);
      void loadBudget();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function poll(id: string) {
    apiFetch(`${API_URL}/api/planet/jobs/${id}`)
      .then(async (r) => {
        const payload = await r.json().catch(() => null);
        if (!r.ok) throw new Error(apiError(payload, "The question could not be loaded."));
        setJob(payload as Job);
        if (["queued", "running"].includes((payload as Job).status)) timer.current = window.setTimeout(() => poll(id), 1500);
        else void loadBudget();
      })
      .catch((e: Error) => setError(e.message));
  }

  useEffect(() => {
    void loadBudget();
    // A question still running on the server is shown again; a finished old answer is not (the page opens empty).
    apiFetch(`${API_URL}/api/planet/current`)
      .then(async (r) => (r.ok ? ((await r.json()) as { job: Job | null }) : null))
      .then((payload) => {
        if (payload?.job && ["queued", "running"].includes(payload.job.status)) {
          setJob(payload.job);
          if (payload.job.question) setQuestion(payload.job.question);
          poll(payload.job.id);
        }
      })
      .catch(() => undefined);
    return () => window.clearTimeout(timer.current);
  }, []);

  async function ask(event?: { preventDefault: () => void }) {
    event?.preventDefault();
    setError("");
    setBusy(true);
    setJob(null);
    try {
      const response = await apiFetch(`${API_URL}/api/planet/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiError(payload, "This question could not be answered."));
      setJob(payload as Job);
      poll((payload as Job).id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const palette = job?.plan.metric === "gain" ? GAIN_COLORS : LOSS_COLORS;
  const max = Math.max(0, ...(job?.ranking ?? []).map((r) => r.value_percent));
  const boxes: MapBox[] = useMemo(() => {
    if (!job) return [];
    return job.places.map((row) => {
      const ranked = job.ranking.find((r) => r.name === row.name);
      return {
        id: row.name,
        bbox: row.place.bbox,
        color: ranked ? colorFor(ranked.value_percent, max, palette) : "#9ca3af",
        label: ranked ? `#${ranked.rank} ${row.label || row.name}` : row.label || row.name,
        detail: ranked ? `${ranked.value_percent.toFixed(1)}% · ${ranked.km2.toFixed(1)} km²` : STATUS_TEXT[row.status],
      };
    });
  }, [job, max, palette]);
  const bounds = useMemo(() => {
    const all = job?.places.map((r) => r.place.bbox) ?? [];
    if (!all.length) return [[6, 68], [36, 98]] as [[number, number], [number, number]];
    return [
      [Math.min(...all.map((b) => b[1])) - 1, Math.min(...all.map((b) => b[0])) - 1],
      [Math.max(...all.map((b) => b[3])) + 1, Math.max(...all.map((b) => b[2])) + 1],
    ] as [[number, number], [number, number]];
  }, [job]);
  const running = job && ["queued", "running"].includes(job.status);
  // Pop-up once the WHOLE job is finished (every place, including the full-detail pass).
  const announced = useRef<string | null>(null);
  const sawRunning = useRef(false);
  useEffect(() => {
    if (!job) return;
    const finished = !["queued", "running"].includes(job.status) && !job.places.some((r) => r.refining);
    if (!finished) { sawRunning.current = true; return; }
    if (!sawRunning.current || announced.current === job.id) return;
    announced.current = job.id;
    sawRunning.current = false;
    const ok = job.status === "done" || job.status === "partial";
    notifyOutput("/planet", ok, ok && job.status === "partial" ? "Some places could not be measured; the rest are ready." : "");
  }, [job]);
  const doneCount = job?.places.filter((r) => !["waiting", "running"].includes(r.status)).length ?? 0;

  return (
    <section className="module-page planet-page">
      <header className="page-heading">
        <p>Many places, one question</p>
        <h1>Ask about many places</h1>
        <span>
          Ask about up to {budget?.max_places_per_question ?? 10} places at once. Each place is measured with the same
          satellite change analysis, then ranked. For one area, use <Link href="/ask">One area</Link>.
        </span>
      </header>
      <AskedNote asked={asked} />
      <div className="planet-grid">
        <section className="module-card planet-ask">
          <h2>
            <Earth size={20} />
            Your question
          </h2>
          <form onSubmit={ask}>
            <label htmlFor="planet-question" className="sr-only">
              Question
            </label>
            <textarea id="planet-question" placeholder="Type your question, or pick an example below" value={question} maxLength={500} onChange={(e) => setQuestion(e.target.value)} />
            <div className="planet-examples">
              {EXAMPLES.map((ex) => (
                <button key={ex} type="button" onClick={() => setQuestion(ex)}>
                  {ex}
                </button>
              ))}
            </div>
            <button className="run-button" type="submit" disabled={busy || Boolean(running) || question.trim().length < 3}>
              <Send size={16} /> {busy ? "Planning…" : running ? "Measuring places…" : "Ask"}
            </button>
            {running && (
              <button className="run-button secondary" type="button" onClick={() => void cancel()}>
                Cancel this question
              </button>
            )}
          </form>
          {budget && (
            <p className="planet-meta">
              <span>
                Your places left today: {budget.your_places_left_today} of {budget.your_daily_places}
              </span>
              {budget.quota_blocked_until && <span>Satellite processing paused until {budget.quota_blocked_until}</span>}
            </p>
          )}
          {error && (
            <p className="api-error" role="alert">
              {error}
            </p>
          )}
          {job && (
            <>
              <h2 style={{ marginTop: 16 }}>
                Progress ({doneCount} of {job.places.length})
              </h2>
              <ol className="planet-progress" aria-live="polite">
                {job.places.map((row) => (
                  <li key={row.name}>
                    <span>{row.label || row.name}</span>
                    <span className={`state-${row.status}`} title={row.message}>
                      {rowState(row)}
                    </span>
                  </li>
                ))}
              </ol>
              {job.progress && (
                <p className="planet-progress-note" aria-live="polite">
                  {job.progress}
                  {running && job.elapsed_seconds !== undefined ? ` ${Math.round(job.elapsed_seconds)} s so far.` : ""}
                </p>
              )}
              {job.places.some((row) => row.status === "failed" && row.message) && (
                <ul className="planet-notes">
                  {job.places
                    .filter((row) => row.status === "failed" && row.message)
                    .map((row) => (
                      <li key={row.name}>
                        {row.label || row.name}: {row.message}
                      </li>
                    ))}
                </ul>
              )}
              {job.plan.notes.length > 0 && (
                <ul className="planet-notes">
                  {job.plan.notes.map((n) => (
                    <li key={n}>{n}</li>
                  ))}
                </ul>
              )}
            </>
          )}
        </section>
        <section className="module-card">
          <h2>Result</h2>
          {job?.sample_values && <p className="planet-banner">Sample values for testing: not real satellite measurements.</p>}
          {job?.message && <p className="planet-banner">{job.message}</p>}
          {job && running && job.ranking.some((r) => r.detail === "quick") && (
            <p className="planet-answer-note" aria-live="polite">
              <b>Your answer is ready (quick estimate).</b> Full detail is being added in the background:{" "}
              {job.ranking.filter((r) => r.detail === "full").length} of {job.places.length} places done
              {job.elapsed_seconds !== undefined ? `, ${Math.round(job.elapsed_seconds)} s so far` : ""}. The numbers may
              shift a little; the ranking below updates by itself.
            </p>
          )}
          {job?.summary && <p className="planet-summary">{plainAnswer(job.summary)}</p>}
          {job && <BoxMap boxes={boxes} bounds={bounds} />}
          {job && job.ranking.length > 0 && (
            <>
              <div className="planet-legend">
                <span>
                  <i className="planet-swatch" style={{ background: palette[0] }} />
                  Low {job.plan.measure} {job.plan.metric}
                </span>
                <span>
                  <i className="planet-swatch" style={{ background: palette[4] }} />
                  High
                </span>
                <span>
                  <i className="planet-swatch" style={{ background: "#9ca3af" }} />
                  Not measured
                </span>
              </div>
              <table className="planet-table">
                <caption className="sr-only">Ranking</caption>
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Place</th>
                    <th className="num">{job.plan.metric === "loss" ? "Lost" : "Gained"} (% of clear pixels)</th>
                    <th className="num">km²</th>
                  </tr>
                </thead>
                <tbody>
                  {job.ranking.map((r) => (
                    <tr key={r.name}>
                      <td>{r.rank}</td>
                      <td>
                        <i className="planet-swatch" style={{ background: colorFor(r.value_percent, max, palette) }} />
                        {r.label || r.name}
                        {r.detail === "quick" && <span className="planet-quick"> quick estimate</span>}
                      </td>
                      <td className="num">{r.value_percent.toFixed(1)}%</td>
                      <td className="num">{r.km2.toFixed(1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="planet-meta">
                Measured: {job.plan.measure} {job.plan.metric}, March–May {job.plan.before_year} vs March–May{" "}
                {job.plan.after_year}, built-in cities use a 33 × 33 km box. Seasons, clouds and haze can create apparent change.
                A quick estimate uses a 512 × 512 grid and appears first; full detail (1920 × 1920 grid, read from the 20 m satellite layer) then replaces it.
                Asking the same question again uses saved results.
              </p>
            </>
          )}
          {!job && <p className="module-note">Ask a question to see the ranking, the map and a short summary here.</p>}
        </section>
      </div>
    </section>
  );
}
