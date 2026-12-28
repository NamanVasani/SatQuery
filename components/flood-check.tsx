"use client";
import { PreviewPicture, recentWindow, useQuickPreview } from "@/components/preview-picture";
import { askForArea } from "@/lib/area-guard";
import { notifyOutput } from "@/components/module-jobs";

import { useState, useEffect, useRef } from "react";
import { AskedNote, askBox, useAskHandoff } from "@/components/ask-handoff";
import { ScanSearch, Waves } from "lucide-react";
import { Button } from "@/components/ui/button";
import BoxPicker from "@/components/box-picker";
import type { FieldBox } from "@/components/field-map";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { useSatQuery } from "@/components/satquery-provider";
import { COPERNICUS, NATURAL_EARTH } from "@/lib/reports";
import "@/app/farm-flood.css";
import ReadyPlaces, { LiveNote, OwnPlaceCheck, RunError, useReadyOnly } from "@/components/ready-places";
import RunProgress from "@/components/run-progress";
import FloodResultView, { type FloodResult } from "@/components/flood-result";

const SIZES = [
  { label: "Village (2 km)", metres: 2000 },
  { label: "Town (5 km)", metres: 5000 },
  { label: "Area (10 km)", metres: 10000 },
  { label: "Wide area (20 km)", metres: 20000 },
  { label: "District part (30 km)", metres: 30000 },
];

export default function FloodCheck() {
  const { saveExtraReport, selectedOption } = useSatQuery();
  const readyOnly = useReadyOnly("/flood");
  const [box, setBox] = useState<FieldBox | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const quick = useQuickPreview();
  const [result, setResult] = useState<FloodResult | null>(null);
  const run = async () => {
    if (!box) return askForArea("Select your area on the map first: click inside your country on the map to put a square there, then press the button again.");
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
  const [autoRun, setAutoRun] = useState(0);
  // A ready place was picked: the map zooms to it.
  const [focus, setFocus] = useState(false);
  const asked = useAskHandoff("/flood", (a) => {
    setBox(askBox(a.plan.place, 10_000, 0.5));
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
        <p>Radar · works through clouds{readyOnly ? "" : " · any country"}</p>
        <h1>Is it flooded now?</h1>
        <span>Is my area flooded? Compares the latest Sentinel-1 radar pass with a dry-season picture of the same place.</span>
      </header>
      <AskedNote asked={asked} />
      <ReadyPlaces
        page="/flood"
        busy={busy}
        onPick={(ready) => {
          setBox([...ready.box!]);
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
          defaultSize={10000}
          maxDegrees={0.5}
          noun="area"
          overlay={result ? { png: result.flood_map_png, bbox: result.bbox } : null}
          disabled={busy}
          readyOnly={readyOnly}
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

          <OwnPlaceCheck page="/flood" busy={busy}>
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
          <p className="module-note">Uses the newest radar pass from the last 24 days and one from this place’s own dry season (found from its usual monthly rain). Works in any country.</p>
          <LiveNote>Live check, it can take a few minutes.</LiveNote>
          </OwnPlaceCheck>
          <RunError message={error} />
        </section>
        <section className="module-card" aria-label="Flood check result">
          <h2>3. Result</h2>
          {busy ? (
            <>
              <RunProgress
                mode="flood"
                box={box}
                steps={[
                  { label: "Find the newest radar pass (last 24 days)", done: Boolean(quick.src) },
                  { label: "Find a radar picture from this place's dry season", done: false },
                  { label: "Compare the two and mask hills, towns and forests", done: false },
                  { label: "Make the Full HD flood map", done: false },
                ]}
              />
              {quick.src && <PreviewPicture src={quick.src} alt="Latest radar picture (quick preview)" />}
            </>
          ) : !result ? (
            <p className="module-note">{readyOnly ? "Pick a ready place. Its saved result appears here." : selectedOption ? "Choose an area and press “Check for flooding”. The result appears here." : "Start by searching a country above the map."}</p>
          ) : (
            <FloodResultView result={result} />
          )}
        </section>
      </div>
    </section>
  );
}
