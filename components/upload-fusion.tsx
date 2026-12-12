"use client";
import { notifyOutput } from "@/components/module-jobs";
import { useEffect, useRef, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { API_URL, useSatQuery } from "./satquery-provider";
import { plainLimitations } from "@/lib/plain-text";
import { apiFetch } from "@/lib/api";
import { EvidenceImage } from "./evidence-panel";

type Result = {
  answer: string; question_interpretation: string; acquisition_gap_hours: number;
  optical_png: string; sar_png: string; joint_png: string; joint_signal_tiff: string;
  statistics: { joint_valid_pixels: number; joint_valid_fraction: number; mean_ndwi: number; mean_backscatter_db: number; optical_water_sensitive_fraction: number; low_backscatter_fraction: number; joint_signal_fraction: number };
  declared_metadata: { optical_sensor: string; sar_sensor: string; optical_acquired_at: string; sar_acquired_at: string; polarization: string };
  limitations: string[];
};

export default function UploadFusion() {
  const { saveExtraReport } = useSatQuery();
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [view, setView] = useState("images");
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  return <section className="module-card specialist-panel upload-fusion">
    <h2>Compare uploaded optical and SAR images</h2>
    <p>Use co-registered GeoTIFFs, up to 50 MiB combined. Optical green/NIR bands must already be calibrated reflectance [0,1]; SAR must be calibrated power or dB. Raw sensor DN and amplitude require provider calibration first.</p>
    <form onSubmit={async event => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      const text = (name: string) => { const value = fields.get(name); return typeof value === "string" ? value : ""; };
      const metadata = { green_band: Number(text("green_band")), nir_band: Number(text("nir_band")), sar_band: Number(text("sar_band")), optical_units: "reflectance_0_1",
        sar_units: text("sar_units"), polarization: text("polarization"), backscatter_quantity: text("backscatter_quantity"), optical_sensor: text("optical_sensor"), sar_sensor: text("sar_sensor"),
        optical_acquired_at: `${text("optical_acquired_at")}Z`, sar_acquired_at: `${text("sar_acquired_at")}Z`, calibration_reference: text("calibration_reference") };
      const data = new FormData(); data.append("metadata", JSON.stringify(metadata));
      data.append("optical", fields.get("optical") as File); data.append("sar", fields.get("sar") as File);
      setBusy(true); setResult(null); setError("");
      const controller = new AbortController(); active.current = controller;
      try {
        const response = await apiFetch(`${API_URL}/api/uploads/geotiff/optical-sar`, {method: "POST", body: data, signal: AbortSignal.any([controller.signal, AbortSignal.timeout(120000)])});
        const payload = await response.json() as Result & {detail?: string};
        if (!response.ok) throw new Error(typeof payload.detail === "string" ? payload.detail : "Uploaded sensor comparison failed");
        setResult(payload); notifyOutput("/uploads");
        void saveExtraReport({ module: "GeoTIFF Upload · Optical and radar", uploaded: true, question: "Do the optical and radar images both show water?",
          answer: payload.answer, limitations: plainLimitations(payload.limitations),
          images: { "Optical water signal": payload.optical_png, "Radar signal": payload.sar_png, "Both signals": payload.joint_png },
          charts: [{ title: "Water-like signals", unit: "%", bars: [
            { label: "Optical", value: Math.round(payload.statistics.optical_water_sensitive_fraction * 1000) / 10 },
            { label: "Low radar", value: Math.round(payload.statistics.low_backscatter_fraction * 1000) / 10 },
            { label: "Both", value: Math.round(payload.statistics.joint_signal_fraction * 1000) / 10 }] }] }).catch(() => undefined);
      } catch (cause) { setError(cause instanceof Error ? cause.message : "Uploaded sensor comparison failed"); notifyOutput("/uploads", false, cause instanceof Error ? cause.message : "");; }
      finally { active.current = null; setBusy(false); }
    }}>
      <fieldset disabled={busy}>
        <label className="module-field">Optical reflectance GeoTIFF<input className="file-picker" type="file" name="optical" accept=".tif,.tiff" required /></label>
        <label className="module-field">Calibrated SAR GeoTIFF<input className="file-picker" type="file" name="sar" accept=".tif,.tiff" required /></label>
        <div className="date-grid">
          <label className="module-field">Green band number<input type="number" name="green_band" min={1} max={32} required /></label>
          <label className="module-field">NIR band number<input type="number" name="nir_band" min={1} max={32} required /></label>
          <label className="module-field">SAR band number<input type="number" name="sar_band" min={1} max={32} required /></label>
          <label className="module-field">SAR units<select name="sar_units" aria-label="SAR units" defaultValue="" required><option value="" disabled>Choose known units</option><option value="db">Calibrated dB</option><option value="linear_power">Calibrated linear power</option></select></label>
          <label className="module-field">SAR polarization<select name="polarization" aria-label="SAR polarization" defaultValue="" required><option value="" disabled>Choose known polarization</option>{["VV", "VH", "HH", "HV"].map(value => <option key={value}>{value}</option>)}</select></label>
          <label className="module-field">Backscatter quantity<select name="backscatter_quantity" aria-label="Backscatter quantity" defaultValue="" required><option value="" disabled>Choose calibrated quantity</option><option value="sigma0">Sigma zero</option><option value="gamma0">Gamma zero</option></select></label>
          <label className="module-field">Declared optical sensor<input name="optical_sensor" minLength={2} maxLength={80} required /></label>
          <label className="module-field">Declared SAR sensor<input name="sar_sensor" minLength={2} maxLength={80} required /></label>
          <label className="module-field">Optical acquisition (UTC)<input type="datetime-local" step="any" name="optical_acquired_at" required /></label>
          <label className="module-field">SAR acquisition (UTC)<input type="datetime-local" step="any" name="sar_acquired_at" required /></label>
        </div>
        <label className="module-field">Calibration reference<input name="calibration_reference" minLength={8} maxLength={500} placeholder="Provider product or calibration document identifier" required /></label>
        <button className="run-button" type="submit">{busy ? "Comparing uploaded sensors…" : "Compare uploaded sensors"}</button>
      </fieldset>
    </form>
    {busy && <button onClick={() => active.current?.abort(new Error("Uploaded sensor comparison cancelled"))}>Cancel uploaded sensor comparison</button>}
    {error && <p role="alert">{error}</p>}
    {result && <div aria-live="polite">
      <p>{result.answer}</p><p>{result.question_interpretation}</p>
      <p>Mean NDWI {result.statistics.mean_ndwi.toFixed(3)} · {result.declared_metadata.polarization} {result.statistics.mean_backscatter_db.toFixed(2)} dB · {result.statistics.joint_valid_pixels} common valid sampled pixels ({(result.statistics.joint_valid_fraction*100).toFixed(1)}% coverage).</p>
      <fieldset aria-label="Uploaded sensor result view">{[["images", "Images"], ["graphs", "Graphs"], ["both", "Images and graphs"]].map(([value, label]) => <button type="button" key={value} aria-pressed={view === value} onClick={() => setView(value)}>{label}</button>)}</fieldset>
      {view !== "images" && <figure><figcaption>Water-sensitive signals among common valid sampled pixels (%)</figcaption><ResponsiveContainer width="100%" height={230}><BarChart layout="vertical" data={[
        {name:"Optical signal", percent:result.statistics.optical_water_sensitive_fraction*100}, {name:"Low radar signal", percent:result.statistics.low_backscatter_fraction*100}, {name:"Joint signal", percent:result.statistics.joint_signal_fraction*100}]} margin={{left:20,right:20}}>
        <CartesianGrid strokeDasharray="3 3" /><XAxis type="number" domain={[0,100]} unit="%" /><YAxis type="category" dataKey="name" width={105} /><Tooltip /><Bar dataKey="percent" name="Common valid sampled pixels (%)" fill="#246bfe" />
      </BarChart></ResponsiveContainer></figure>}
      {view !== "graphs" && <div>{([
        ["optical_png", `NDWI evidence · declared ${result.declared_metadata.optical_sensor} · ${result.declared_metadata.optical_acquired_at}`],
        ["sar_png", `Calibrated SAR evidence · declared ${result.declared_metadata.sar_sensor} · ${result.declared_metadata.sar_acquired_at}`],
        ["joint_png", "Joint threshold evidence; cyan marks both signals, not validated water labels"],
      ] as const).map(([key, caption]) => <figure key={key}><figcaption>{caption}</figcaption><div className="result-image"><EvidenceImage key={result[key]} src={result[key]} alt={caption} /></div></figure>)}</div>}
      {plainLimitations(result.limitations).map(text => <p key={text}>{text}</p>)}
      <p><a download="satquery-joint-threshold-signal.tif" href={result.joint_signal_tiff}>Download sampled georeferenced signal</a></p>
    </div>}
  </section>;
}
