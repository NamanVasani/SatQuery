"use client";
import { askForArea } from "@/lib/area-guard";
import { notifyOutput } from "@/components/module-jobs";
import { useEffect, useRef, useState } from "react";
import { RunError } from "@/components/ready-places";
import { API_URL, useSatQuery } from "./satquery-provider";
import { apiFetch } from "@/lib/api";
import { savedOn } from "@/lib/ready";
import { plainAnswer, plainLimitations } from "@/lib/plain-text";

type Result = { answer: string; acquisition_gap_hours: number; statistics: { mean_ndwi: number; mean_vv_db: number; mean_vh_db: number; joint_valid_pixels: number }; limitations: string[] };

export default function FusionPanel() {
  const { bbox, dateFrom, dateTo, cloud, areaReady, saveExtraReport } = useSatQuery();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  return <section className="module-card specialist-panel"><h2>Check water with optical and radar together</h2>
    <p>See whether the optical image and the radar image both show water in the selected area. The two images must be taken within three days of each other.</p>
    <button type="button" className="run-button" disabled={busy} onClick={async () => {
      if (!areaReady) return askForArea();
      setBusy(true); setError(""); setResult(null);
      const controller = new AbortController(); active.current = controller;
      try {
        const response = await apiFetch(`${API_URL}/api/analysis/optical-sar`, { method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({west: bbox[0], south: bbox[1], east: bbox[2], north: bbox[3], date_from: dateFrom, date_to: dateTo, max_cloud_cover: cloud[0]}), signal: AbortSignal.any([controller.signal, AbortSignal.timeout(600_000)]) });
        const payload = await response.json() as Result & {detail?: string};
        if (!response.ok) throw new Error(typeof payload.detail === "string" ? payload.detail : "The water check could not be completed. Please try again.");
        setResult(payload); notifyOutput("/radar");
        void saveExtraReport({ saved: savedOn(response), module: "SAR Radar · Optical and radar water check", question: "Do the optical and radar images both show water?",
          answer: payload.answer, limitations: plainLimitations(payload.limitations),
          details: [`Images taken ${payload.acquisition_gap_hours.toFixed(1)} hours apart`],
          credits: ["Contains modified Copernicus Sentinel-1 and Sentinel-2 data, via the Copernicus Data Space Ecosystem.", "Place names and borders: Natural Earth (public domain). Local-script place names: GeoNames (geonames.org), CC BY 4.0."] }).catch(() => undefined);
      } catch (cause) { setError(cause instanceof Error ? cause.message : "The water check could not be completed. Please try again."); notifyOutput("/radar", false, cause instanceof Error ? cause.message : "");; }
      finally { active.current = null; setBusy(false); }
    }}>{busy ? "Checking…" : "Check water with both"}</button>
    {busy && <button type="button" className="secondary-button" onClick={() => active.current?.abort(new Error("Check cancelled"))}>Cancel</button>}
    <RunError message={error} />
    {result && <div aria-live="polite"><p>{plainAnswer(result.answer)}</p>
      <p>Images taken {result.acquisition_gap_hours.toFixed(1)} hours apart</p>
      {plainLimitations(result.limitations).map(text => <p key={text}>{text}</p>)}
    </div>}
  </section>;
}
