"use client";
import { useEffect, useRef, useState } from "react";
import { API_URL, useSatQuery } from "./satquery-provider";
import { EvidenceImage } from "./evidence-panel";

type Result = {answer: string; caption: string; preview_png: string; mask_png: string; limitations: string[]; vqa_limitations?:string[]; vqa_error?:string; grounding_limitations?:string[]; caption_hypothesis?:string; caption_error?:string; caption_limitations?:string[]};
export default function SceneQuestion({ uploaded = false }: {uploaded?: boolean}) {
  const {bbox, dateFrom, dateTo, cloud, hasSelectedLocation} = useSatQuery();
  const [question, setQuestion] = useState("Describe this scene");
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [vqaProfile, setVqaProfile] = useState("rsvqa_lr");
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  return <section className="module-card specialist-panel"><h2>Ask about this scene</h2>
    <p>Ask for a description or class fractions using {uploaded ? "the experimental aerial RGB model" : "the experimental four-class satellite model"}, or “Highlight water” to select a class mask. Visual questions use RSVQA-LR; uploaded images can instead use the experimental VRSBench aerial specialist. Count answers are learned categories, not measured object counts.</p>
    {uploaded && <label>Scene GeoTIFF or RGB TIFF<input type="file" accept=".tif,.tiff" disabled={busy} onChange={event => setFile(event.target.files?.[0] ?? null)} /></label>}
    {uploaded && <label className="module-field">VQA specialist<select aria-label="VQA specialist" value={vqaProfile} onChange={event => setVqaProfile(event.target.value)} disabled={busy}><option value="rsvqa_lr">Sentinel-2 RGB · RSVQA-LR</option><option value="vrsbench">Aerial RGB · VRSBench (experimental)</option></select></label>}
    <label>Scene question<input value={question} maxLength={500} onChange={event => setQuestion(event.target.value)} disabled={busy} /></label>
    <button disabled={busy || (uploaded ? !file : !hasSelectedLocation) || question.trim().length < 3} onClick={async () => {
      setBusy(true); setError(""); setResult(null);
      const controller = new AbortController(); active.current = controller;
      try {
        const data = new FormData();
        if (file) data.append("file", file);
        data.append("question", question);
        data.append("vqa_profile", vqaProfile);
        const response = await fetch(`${API_URL}${uploaded ? "/api/uploads/geotiff/question" : "/api/analysis/scene-question"}`, {method: "POST", headers: uploaded ? undefined : {"Content-Type": "application/json"},
          body: uploaded ? data : JSON.stringify({west:bbox[0], south:bbox[1], east:bbox[2], north:bbox[3], date_from:dateFrom, date_to:dateTo, max_cloud_cover:cloud[0], question}), signal:AbortSignal.any([controller.signal, AbortSignal.timeout(180000)])});
        const payload = await response.json() as Result & {detail?:string};
        if (!response.ok) throw new Error(typeof payload.detail === "string" ? payload.detail : "Scene question failed");
        setResult(payload);
      } catch(cause) {setError(cause instanceof Error ? cause.message : "Scene question failed");}
      finally {active.current = null; setBusy(false);}
    }}>{busy ? "Analyzing scene…" : "Answer scene question"}</button>
    {busy && <button onClick={() => active.current?.abort(new Error("Scene analysis cancelled"))}>Cancel scene analysis</button>}
    {error && <p role="alert">{error}</p>}
    {result && <div aria-live="polite"><p>{result.answer}</p><p>{result.caption}</p>
      {result.caption_hypothesis && <p><strong>Experimental caption hypothesis: </strong>{result.caption_hypothesis}</p>}
      {result.caption_error && <p role="alert">Caption unavailable: {result.caption_error} Class estimates remain visible.</p>}
      {result.vqa_error && <p role="alert">VQA unavailable: {result.vqa_error} Class estimates remain visible.</p>}
      <div className="comparison-images">{(["preview_png", "mask_png"] as const).map(key => <div className="result-image" key={key}><EvidenceImage key={result[key]} src={result[key]} alt={key === "preview_png" ? "Source optical scene" : "Experimental land-cover or selected-class mask"} /></div>)}</div>
      {result.limitations.map(text => <p key={text}>{text}</p>)}
      {result.vqa_limitations?.map(text => <p key={text}>{text}</p>)}
      {result.grounding_limitations?.map(text => <p key={text}>{text}</p>)}
      {result.caption_limitations?.map(text => <p key={text}>{text}</p>)}
      <a download="satquery-scene-answer.json" href={`data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify(result,null,2))}`}>Download scene answer and sources</a>
    </div>}
  </section>;
}
