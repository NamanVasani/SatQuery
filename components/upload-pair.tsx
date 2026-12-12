"use client";
import { notifyOutput } from "@/components/module-jobs";
import { useEffect, useRef, useState } from "react";
import { EvidenceImage } from "./evidence-panel";
import { API_URL, useSatQuery } from "./satquery-provider";
import { plainAnswer, plainLimitations } from "@/lib/plain-text";
import { apiFetch } from "@/lib/api";

type PairResult = { answer: string; before_png: string; after_png: string; change_png: string; limitations: string[]; experimental_class_changes: {label:string; before_fraction:number; after_fraction:number; delta_percentage_points:number}[]; change_answer?:string; change_vqa_error?:string; change_vqa_limitations?:string[] };

// Same class names as the single-image result ("Other / background", not "background").
const PAIR_CLASS_NAMES: Record<string, string> = { background: "Other / background", building: "Buildings", woodland: "Woodland", water: "Water", road: "Roads" };

export default function UploadPair() {
  const { saveExtraReport } = useSatQuery();
  const [result, setResult] = useState<PairResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  return <section className="module-card specialist-panel upload-fusion">
    <h2>Compare aligned RGB GeoTIFFs</h2>
    <p>Upload a before and an after image of exactly the same place (up to 50 MB together). SatQuery shows where the colours changed.</p>
    <form onSubmit={async event => {
      event.preventDefault();
      const data = new FormData(event.currentTarget);
      setBusy(true); setError(""); setResult(null);
      const controller = new AbortController(); active.current = controller;
      try {
        const response = await apiFetch(`${API_URL}/api/uploads/geotiff/change`, { method: "POST", body: data, signal: AbortSignal.any([controller.signal, AbortSignal.timeout(120000)]) });
        const payload = await response.json() as PairResult & { detail?: string };
        if (!response.ok) throw new Error(typeof payload.detail === "string" ? payload.detail : "Pair analysis failed");
        setResult(payload); notifyOutput("/uploads");
        const asked = data.get("question");
        void saveExtraReport({ module: "GeoTIFF Upload · Compare two images", uploaded: true,
          question: typeof asked === "string" && asked.trim() ? asked.trim() : "What changed between the two images?",
          answer: payload.answer, details: payload.change_answer ? [payload.change_answer] : [], limitations: plainLimitations([...payload.limitations, ...(payload.change_vqa_limitations ?? [])]),
          images: { Before: payload.before_png, After: payload.after_png, Change: payload.change_png },
          charts: [{ title: "Land-cover change", unit: " points", bars: payload.experimental_class_changes.map(row => ({ label: PAIR_CLASS_NAMES[row.label] ?? row.label.replace(/_/g, " "), value: Math.round(row.delta_percentage_points * 10) / 10 })) }] }).catch(() => undefined);
      } catch (cause) { setError(cause instanceof Error ? cause.message : "Pair analysis failed"); notifyOutput("/uploads", false, cause instanceof Error ? cause.message : "");; }
      finally { active.current = null; setBusy(false); }
    }}>
      <label className="module-field">Before<input className="file-picker" type="file" name="before" accept=".tif,.tiff" required disabled={busy} /></label>
      <label className="module-field">After<input className="file-picker" type="file" name="after" accept=".tif,.tiff" required disabled={busy} /></label>
      <label className="module-field">Optional change question<input name="question" maxLength={500} placeholder="Have the regions of buildings changed?" disabled={busy} /></label>
      <button className="run-button" type="submit" disabled={busy}>{busy ? "Comparing…" : "Compare pair"}</button>
    </form>
    {busy && <button onClick={() => active.current?.abort(new Error("Pair analysis cancelled"))}>Cancel pair analysis</button>}
    {error && <p role="alert">{error}</p>}
    {result && <div aria-live="polite"><p>{plainAnswer(result.answer)}</p>
      {result.change_answer && <p>{result.change_answer}</p>}
      {result.change_vqa_error && <p role="alert">Change answer unavailable: {result.change_vqa_error} The measured differences below still apply.</p>}
      <h3>Estimated land-cover changes</h3>
      {result.experimental_class_changes.map(row => <p key={row.label}>{PAIR_CLASS_NAMES[row.label] ?? row.label}: {(row.before_fraction*100).toFixed(1)}% → {(row.after_fraction*100).toFixed(1)}% ({row.delta_percentage_points > 0 ? '+' : ''}{row.delta_percentage_points.toFixed(1)} percentage points)</p>)}
      {(["before_png", "after_png", "change_png"] as const).map(key => <figure key={key}><figcaption>{key.replace("_png", "")}</figcaption><div className="result-image"><EvidenceImage key={result[key]} src={result[key]} alt={`${key.replace("_png", "")} aligned raster`} /></div></figure>)}
      {plainLimitations([...result.limitations, ...(result.change_vqa_limitations ?? [])]).map(text => <p key={text}>{text}</p>)}
    </div>}
  </section>;
}
