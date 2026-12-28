"use client";
import { askForArea } from "@/lib/area-guard";
import { useEffect, useRef, useState } from "react";
import { API_URL, usePageNotify, useSatQuery } from "./satquery-provider";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { savedOn } from "@/lib/ready";
import { EvidenceImage } from "./evidence-panel";
import { plainAnswer, plainLimitations } from "@/lib/plain-text";
import { RunError } from "@/components/ready-places";

type Result = {answer: string; caption: string; preview_png: string; mask_png: string; limitations: string[]; vqa_limitations?:string[]; vqa_error?:string; grounding_limitations?:string[]; caption_hypothesis?:string; caption_error?:string; caption_limitations?:string[]};
/** Answered from the land types alone. Questions that need a picture-reading model do not fit on the light server. */
const LIGHT_QUESTIONS = ["Highlight water", "Highlight trees", "Highlight buildings", "How much is built-up?"];
export default function SceneQuestion() {
  const {bbox, dateFrom, dateTo, cloud, areaReady, saveExtraReport} = useSatQuery();
  const {light} = useAuth();
  const [question, setQuestion] = useState(light ? LIGHT_QUESTIONS[0] : "Describe this scene");
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const notify = usePageNotify();
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  return <section className="module-card specialist-panel"><h2>Ask about this scene</h2>
    <p>Ask for a description of the scene, how much of it is water, trees or built-up land, or say “Highlight water” to see where it is. Answers are estimates; counts are rough categories, not exact numbers.</p>
    {light && <div className="ready-questions" aria-label="Example questions">
      {LIGHT_QUESTIONS.map((text) => <button key={text} type="button" className="secondary-button" disabled={busy} aria-pressed={question === text} onClick={() => setQuestion(text)}>{text}</button>)}
    </div>}
    <label>Scene question<input value={question} maxLength={500} onChange={event => setQuestion(event.target.value)} disabled={busy} /></label>
    <button type="button" className="run-button" disabled={busy || question.trim().length < 3} onClick={async () => {
      if (!areaReady) return askForArea();
      setBusy(true); setError(""); setResult(null);
      const controller = new AbortController(); active.current = controller;
      try {
        const response = await apiFetch(`${API_URL}/api/analysis/scene-question`, {method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({west:bbox[0], south:bbox[1], east:bbox[2], north:bbox[3], date_from:dateFrom, date_to:dateTo, max_cloud_cover:cloud[0], question}), signal:AbortSignal.any([controller.signal, AbortSignal.timeout(600_000)])});
        const payload = await response.json() as Result & {detail?:string};
        if (!response.ok) throw new Error(typeof payload.detail === "string" ? payload.detail : "The question could not be answered. Please try again.");
        setResult(payload); notify(true);
        void saveExtraReport({ saved: savedOn(response), module: "Land Cover · Scene question", question, answer: payload.answer,
          details: payload.caption ? [payload.caption] : [], limitations: plainLimitations([...payload.limitations, ...(payload.vqa_limitations ?? []), ...(payload.grounding_limitations ?? []), ...(payload.caption_limitations ?? [])]),
          images: { "Scene image": payload.preview_png, "Highlighted classes": payload.mask_png } }).catch(() => undefined);
      } catch(cause) {setError(cause instanceof Error ? cause.message : "The question could not be answered. Please try again."); notify(false, cause instanceof Error ? cause.message : "");}
      finally {active.current = null; setBusy(false);}
    }}>{busy ? "Analyzing scene…" : "Answer scene question"}</button>
    {busy && <button type="button" className="secondary-button" onClick={() => active.current?.abort(new Error("Scene analysis cancelled"))}>Cancel scene analysis</button>}
    <RunError message={error} />
    {result && <div aria-live="polite"><p>{plainAnswer(result.answer)}</p>{result.caption && <p>{plainAnswer(result.caption)}</p>}
      {result.caption_hypothesis && <p><strong>Possible description: </strong>{result.caption_hypothesis}</p>}
      {result.caption_error && <p role="alert">Description unavailable: {result.caption_error} Class estimates remain visible.</p>}
      {result.vqa_error && <p role="alert">Answer unavailable: {result.vqa_error} Class estimates remain visible.</p>}
      <div className="comparison-images">{(["preview_png", "mask_png"] as const).map(key => <div className="result-image" key={key}><EvidenceImage key={result[key]} src={result[key]} alt={key === "preview_png" ? "Scene image" : "Highlighted land-cover classes"} /></div>)}</div>
      {plainLimitations([...result.limitations, ...(result.vqa_limitations ?? []), ...(result.grounding_limitations ?? []), ...(result.caption_limitations ?? [])]).map(text => <p key={text}>{text}</p>)}
    </div>}
  </section>;
}
