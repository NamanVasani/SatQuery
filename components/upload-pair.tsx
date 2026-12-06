"use client";
import { useEffect, useRef, useState } from "react";
import { EvidenceImage } from "./evidence-panel";
import { API_URL } from "./satquery-provider";

type PairResult = { answer: string; before_png: string; after_png: string; change_png: string; limitations: string[]; experimental_class_changes: {label:string; before_fraction:number; after_fraction:number; delta_percentage_points:number}[]; change_answer?:string; change_vqa_error?:string; change_vqa_limitations?:string[] };

export default function UploadPair() {
  const [result, setResult] = useState<PairResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  return <section className="module-card specialist-panel upload-fusion">
    <h2>Compare aligned RGB GeoTIFFs</h2>
    <p>Upload before and after images on the same pixel grid. Combined upload limit: 50 MiB. This measures RGB differences.</p>
    <form onSubmit={async event => {
      event.preventDefault();
      const data = new FormData(event.currentTarget);
      setBusy(true); setError(""); setResult(null);
      const controller = new AbortController(); active.current = controller;
      try {
        const response = await fetch(`${API_URL}/api/uploads/geotiff/change`, { method: "POST", body: data, signal: AbortSignal.any([controller.signal, AbortSignal.timeout(120000)]) });
        const payload = await response.json() as PairResult & { detail?: string };
        if (!response.ok) throw new Error(typeof payload.detail === "string" ? payload.detail : "Pair analysis failed");
        setResult(payload);
      } catch (cause) { setError(cause instanceof Error ? cause.message : "Pair analysis failed"); }
      finally { active.current = null; setBusy(false); }
    }}>
      <label className="module-field">Before<input className="file-picker" type="file" name="before" accept=".tif,.tiff" required disabled={busy} /></label>
      <label className="module-field">After<input className="file-picker" type="file" name="after" accept=".tif,.tiff" required disabled={busy} /></label>
      <label className="module-field">Optional change question<input name="question" maxLength={500} placeholder="Have the regions of buildings changed?" disabled={busy} /></label>
      <button className="run-button" type="submit" disabled={busy}>{busy ? "Comparing…" : "Compare pair"}</button>
    </form>
    {busy && <button onClick={() => active.current?.abort(new Error("Pair analysis cancelled"))}>Cancel pair analysis</button>}
    {error && <p role="alert">{error}</p>}
    {result && <div aria-live="polite"><p>{result.answer}</p>
      {result.change_answer && <p>{result.change_answer}</p>}
      {result.change_vqa_error && <p role="alert">Change Q&A unavailable: {result.change_vqa_error} Raster measurements remain visible.</p>}
      {result.change_vqa_limitations?.map(text => <p key={text}>{text}</p>)}
      <h3>Experimental model class changes</h3>
      {result.experimental_class_changes.map(row => <p key={row.label}>{row.label}: {(row.before_fraction*100).toFixed(1)}% → {(row.after_fraction*100).toFixed(1)}% ({row.delta_percentage_points.toFixed(1)} percentage points)</p>)}
      {(["before_png", "after_png", "change_png"] as const).map(key => <figure key={key}><figcaption>{key.replace("_png", "")}</figcaption><div className="result-image"><EvidenceImage key={result[key]} src={result[key]} alt={`${key.replace("_png", "")} aligned raster`} /></div></figure>)}
      {result.limitations.map(text => <p key={text}>{text}</p>)}
      <a download="satquery-upload-change.json" href={`data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify(result, null, 2))}`}>Download comparison report</a>
    </div>}
  </section>;
}
