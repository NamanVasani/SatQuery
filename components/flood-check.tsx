"use client";
import { plainAnswer } from "@/lib/plain-text";
import { PreviewPicture, recentWindow, useQuickPreview } from "@/components/preview-picture";
import { askForArea } from "@/lib/area-guard";
import { notifyOutput } from "@/components/module-jobs";

import { useState } from "react";
import { ScanSearch, Waves } from "lucide-react";
import { Button } from "@/components/ui/button";
import BoxPicker from "@/components/box-picker";
import type { FieldBox } from "@/components/field-map";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { useSatQuery } from "@/components/satquery-provider";
import { COPERNICUS, NATURAL_EARTH } from "@/lib/reports";
import "@/app/farm-flood.css";

type FloodResult = {
  bbox: FieldBox;
  latest_scene: { id: string; date: string };
  reference_scene: { id: string; date: string };
  reference_window: [string, string];
  flooded_share: number;
  flooded_km2: number;
  permanent_water_km2: number;
  analysed_km2: number;
  terrain_masked: boolean;
  dry_ground_checked: boolean;
  flooded: boolean;
  answer: string;
  flood_map_png: string;
  notes: string[];
  limitations: string[];
};

const SIZES = [
  { label: "Village (~2 km)", metres: 2000 },
  { label: "Town (~5 km)", metres: 5000 },
  { label: "Area (~10 km)", metres: 10000 },
  { label: "Wide area (~20 km)", metres: 20000 },
  { label: "District part (~30 km)", metres: 30000 },
];

export default function FloodCheck() {
  const { saveExtraReport, selectedOption } = useSatQuery();
  const [box, setBox] = useState<FieldBox | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const quick = useQuickPreview();
  const [result, setResult] = useState<FloodResult | null>(null);
  const run = async () => {
    if (!box) return askForArea("Select your area on the map first: click the map or draw your own box, then press the button again.");
    if (!box || busy) return;
    setBusy(true);
    setError("");
    try {
      const [west, south, east, north] = box;
      quick.start("/api/satellite/sar-image", { west, south, east, north, country: selectedOption?.country || undefined, ...recentWindow(24) });
      const response = await apiFetch(`${API_URL}/api/analysis/flood-check`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ west, south, east, north, country: selectedOption?.country || undefined }),
        signal: AbortSignal.timeout(600_000),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiError(body, "The flood check could not be completed. Please try again."));
      const flood = body as FloodResult;
      setResult(flood); notifyOutput("/flood");
      void saveExtraReport({
        module: "Flood check",
        box,
        question: "Is this area flooded now?",
        answer: flood.answer,
        details: flood.notes,
        limitations: flood.limitations,
        credits: [COPERNICUS("Sentinel-1", ""), NATURAL_EARTH],
        images: { "Flood map": flood.flood_map_png },
      }).catch(() => setError("The result is shown, but it could not be saved to Reports."));
    } catch (problem) {
      setError(
        problem instanceof Error && problem.name !== "TimeoutError"
          ? problem.message
          : "The satellite service took too long. Please try again.",
      ); notifyOutput("/flood", false, problem instanceof Error ? problem.message : "");;
    } finally {
      setBusy(false);
      quick.clear();
    }
  };
  return (
    <section className="module-page farm-flood-page">
      <header className="page-heading">
        <p>Radar · works through clouds</p>
        <h1>Is it flooded now?</h1>
        <span>Is my area flooded? Compares the latest Sentinel-1 radar pass with a dry-season picture of the same place.</span>
      </header>
      <div className="farm-flood-grid">
        <BoxPicker
          box={box}
          setBox={(next) => {
            setBox(next);
            setResult(null);
          }}
          sizes={SIZES}
          defaultSize={10000}
          maxDegrees={0.5}
          noun="area"
          overlay={result ? { png: result.flood_map_png, bbox: result.bbox } : null}
          disabled={busy}
          mapExtra={result && (
          <div className="map-legend">
            <span><i style={{ background: "#06b6d4" }} /> New water (likely flood)</span>
            <span><i style={{ background: "#1e3a8a" }} /> Water in both pictures</span>
            <span><i style={{ background: "rgba(120,120,120,.6)" }} /> Steep ground, not checked</span>
          </div>
        )}
        />
        <section className="module-card farm-flood-run">
          <h2>2. Check</h2>

          <Button className="run-button" onClick={() => void run()} disabled={busy}>
            {busy ? (
              <>
                <ScanSearch className="animate-pulse" /> Comparing radar pictures…
              </>
            ) : (
              <>
                <Waves /> Check for flooding
              </>
            )}
          </Button>
          <p className="module-note">Uses the newest radar pass from the last 24 days and one from the dry season (Feb–Apr in India).</p>
          {error && (
            <p className="api-error" role="alert">
              {error}
            </p>
          )}
        </section>
        <section className="module-card" aria-label="Flood check result">
          <h2>3. Result</h2>
          {!result && busy && quick.src ? (
            <PreviewPicture src={quick.src} alt="Latest radar picture" />
          ) : !result ? (
            <p className="module-note">Choose an area and press “Check for flooding”. The result appears here.</p>
          ) : (
            <>
              <p className={`flood-answer ${result.flooded ? "is-flooded" : ""}`}>{plainAnswer(result.answer)}</p>
              <div className="stat-row">
                <div className="stat-tile">
                  <span>New water</span>
                  <strong>{(Math.floor(result.flooded_share * 1000 + 0.5 + 1e-9) / 10).toFixed(1)}%</strong>
                  <small>of checked land</small>
                </div>
                <div className="stat-tile">
                  <span>Flooded area</span>
                  <strong>{result.flooded_km2.toFixed(2)} km²</strong>
                  <small>of {result.analysed_km2.toFixed(1)} km² checked</small>
                </div>
                <div className="stat-tile">
                  <span>Usual water</span>
                  <strong>{result.permanent_water_km2.toFixed(2)} km²</strong>
                  <small>not counted</small>
                </div>
              </div>
              <dl className="scene-dates">
                <dt>Latest radar pass</dt>
                <dd>{result.latest_scene.date}</dd>
                <dt>Dry-season picture</dt>
                <dd>
                  {result.reference_scene.date} (searched {result.reference_window[0]} to {result.reference_window[1]})
                </dd>
                <dt>Hill masking</dt>
                <dd>{result.terrain_masked ? "Yes (Copernicus 30 m terrain)" : "Not available this time"}</dd>
                <dt>Dry-ground check</dt>
                <dd>{result.dry_ground_checked ? "Yes (cloud-free optical picture)" : "No cloud-free optical picture"}</dd>
              </dl>
              {result.notes.length > 0 && (
                <ul className="advice-list">
                  {result.notes.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                </ul>
              )}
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
