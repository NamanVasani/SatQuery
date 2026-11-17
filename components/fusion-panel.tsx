"use client";
import { useEffect, useRef, useState } from "react";
import { API_URL, useSatQuery } from "./satquery-provider";

type Result = { answer: string; acquisition_gap_hours: number; statistics: { mean_ndwi: number; mean_vv_db: number; mean_vh_db: number; joint_valid_pixels: number }; limitations: string[] };

export default function FusionPanel() {
  const { bbox, dateFrom, dateTo, cloud, hasSelectedLocation } = useSatQuery();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  return <section className="module-card specialist-panel"><h2>Joint optical–SAR evidence</h2>
    <p>Compare water-sensitive optical and radar signals on the selected area and dates. Observations must be within three days.</p>
    <button disabled={busy || !hasSelectedLocation} onClick={async () => {
      setBusy(true); setError(""); setResult(null);
      const controller = new AbortController(); active.current = controller;
      try {
        const response = await fetch(`${API_URL}/api/analysis/optical-sar`, { method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({west: bbox[0], south: bbox[1], east: bbox[2], north: bbox[3], date_from: dateFrom, date_to: dateTo, max_cloud_cover: cloud[0]}), signal: AbortSignal.any([controller.signal, AbortSignal.timeout(180000)]) });
        const payload = await response.json() as Result & {detail?: string};
        if (!response.ok) throw new Error(typeof payload.detail === "string" ? payload.detail : "Joint analysis failed");
        setResult(payload);
      } catch (cause) { setError(cause instanceof Error ? cause.message : "Joint analysis failed"); }
      finally { active.current = null; setBusy(false); }
    }}>{busy ? "Comparing sensors…" : "Compare optical and SAR"}</button>
    {busy && <button onClick={() => active.current?.abort(new Error("Joint analysis cancelled"))}>Cancel joint analysis</button>}
    {error && <p role="alert">{error}</p>}
    {result && <div aria-live="polite"><p>{result.answer}</p>
      <p>NDWI {result.statistics.mean_ndwi.toFixed(3)} · VV {result.statistics.mean_vv_db.toFixed(2)} dB · VH {result.statistics.mean_vh_db.toFixed(2)} dB</p>
      <p>{result.statistics.joint_valid_pixels} common valid pixels · acquisition gap {result.acquisition_gap_hours.toFixed(1)} hours</p>
      {result.limitations.map(text => <p key={text}>{text}</p>)}
      <a download="satquery-optical-sar.json" href={`data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify(result, null, 2))}`}>Download joint evidence report</a>
    </div>}
  </section>;
}
