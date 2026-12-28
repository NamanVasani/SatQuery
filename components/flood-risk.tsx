"use client";
import { notifyOutput } from "@/components/module-jobs";
import { useEffect, useRef, useState } from "react";
import { AskedNote, askBox, useAskHandoff } from "@/components/ask-handoff";
import { AlertTriangle, ScanSearch, Waves } from "lucide-react";
import { Button } from "@/components/ui/button";
import BoxPicker from "@/components/box-picker";
import ReadyPlaces, { LiveNote, OwnPlaceCheck, RunError, useReadyOnly } from "@/components/ready-places";
import { liveTimeout } from "@/lib/ready";
import RunProgress from "@/components/run-progress";
import type { FieldBox } from "@/components/field-map";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { askForArea } from "@/lib/area-guard";
import { useSatQuery } from "@/components/satquery-provider";
import { NATURAL_EARTH } from "@/lib/reports";
import "@/app/farm-flood.css";

type Level = { id: string; label: string; from: number; share: number; colour: string };
type Reason = { feature: string; label: string; direction: "raises" | "lowers"; area_value: string; region_value: string; effect: number };
type Model = {
  roc_auc_median: number | null;
  roc_auc_range: [number, number] | null;
  held_out_regions?: Array<{ id: string; name: string; roc_auc: number | null }>;
};
type AreaResult = {
  bounds: FieldBox;
  cells: number;
  cell_km: number;
  level: string;
  level_label: string;
  title?: string;
  levels: Level[];
  headline: string;
  meaning: string;
  mean_probability: number;
  overlay_png: string;
  reasons: Reason[];
  model: Model;
  caveats: string[];
};

const SIZES = [
  { label: "Town and fields (10 km)", metres: 10_000 },
  { label: "District part (25 km)", metres: 25_000 },
  { label: "District (50 km)", metres: 50_000 },
  { label: "Large area (100 km)", metres: 100_000 },
];
const pct = (value: number) => `${(value * 100).toFixed(value > 0 && value < 0.1 ? 1 : 0)}%`;
const chance = (lv: Level, next?: Level) => (next ? `${pct(lv.from)}–${pct(next.from)} chance` : `${pct(lv.from)} or more`);
const testedIn = (model: Model) =>
  [...new Set((model.held_out_regions ?? []).map((r) => r.name.split(":")[0].split("/")[0].trim()))].join(", ");

export default function FloodRisk() {
  const { saveExtraReport, selectedOption } = useSatQuery();
  const readyOnly = useReadyOnly("/flood-risk");
  const saveReportRef = useRef(saveExtraReport);
  useEffect(() => {
    saveReportRef.current = saveExtraReport;
  });
  const [box, setBox] = useState<FieldBox | null>(null);
  const [result, setResult] = useState<AreaResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const run = async () => {
    if (!box) return askForArea("Select your area on the map first: click inside your country on the map to put a square there, then press the button again.");
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await apiFetch(`${API_URL}/api/flood-risk/area`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bbox: box }),
        signal: AbortSignal.timeout(liveTimeout(180_000)),
      });
      const body: unknown = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiError(body, "Could not work out the flood risk for this area."));
      const risk = body as AreaResult;
      setResult(risk);
      notifyOutput("/flood-risk");
      void saveReportRef
        .current({
          module: "Flood risk",
          box,
          question: "How likely is this area to flood in a big flood year?",
          answer: `${risk.title ?? `${risk.level_label} flood risk`}. ${risk.headline} ${risk.meaning}`,
          details: risk.reasons.map((r) => `${r.label}: ${r.area_value} here (${r.direction} the risk).`),
          limitations: risk.caveats,
          credits: [NATURAL_EARTH],
          images: { "Flood risk map": risk.overlay_png },
        })
        .catch(() => setError("The result is shown, but it could not be saved to Reports."));
    } catch (err) {
      setResult(null);
      const message = err instanceof Error && err.name !== "TimeoutError" ? err.message : "This took too long. Please try again.";
      setError(message);
      notifyOutput("/flood-risk", false, message);
    } finally {
      setBusy(false);
    }
  };

  const [autoRun, setAutoRun] = useState(0);
  // A ready place was picked: the map zooms to it.
  const [focus, setFocus] = useState(false);
  const asked = useAskHandoff("/flood-risk", (a) => {
    setBox(askBox(a.plan.place, 25_000, 1.05));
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
        <p>Flood risk{readyOnly ? "" : " · any country"}</p>
        <h1>How likely is this area to flood?</h1>
        <span>
          For each 1 km of land, the chance of getting flood water in a big flood year, learnt from satellite flood maps of 2000–2018
          on six continents, and the main reasons why.
        </span>
      </header>
      <AskedNote asked={asked} />
      <ReadyPlaces
        page="/flood-risk"
        busy={busy}
        onPick={(ready) => {
          setBox([...ready.box!]);
          setFocus(true);
          setResult(null);
          setAutoRun((n) => n + 1);
        }}
      />

      <div className="flood-warning" role="note">
        <AlertTriangle size={22} aria-hidden />
        <p>
          <b>Risk from past floods, not a forecast.</b> Not for insurance, legal, property or evacuation decisions. For warnings follow your
          national weather and disaster authority.
        </p>
      </div>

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
          defaultSize={25_000}
          maxDegrees={1.05}
          noun="area"
          overlay={result ? { png: result.overlay_png, bbox: result.bounds } : null}
          disabled={busy}
          readyOnly={readyOnly}
          mapExtra={
            result && (
              <div className="map-legend">
                {result.levels.map((lv) => (
                  <span key={lv.id}>
                    <i style={{ background: lv.colour }} /> {lv.label}
                  </span>
                ))}
              </div>
            )
          }
        />
        <section className="module-card farm-flood-run">
          <h2>2. Check</h2>
          <OwnPlaceCheck page="/flood-risk" busy={busy}>
          <Button className="run-button" onClick={() => void run()} disabled={busy}>
            {busy ? (
              <>
                <ScanSearch className="animate-pulse" /> Working out the risk…
              </>
            ) : (
              <>
                <Waves /> Show flood risk
              </>
            )}
          </Button>
          <p className="module-note">Works in any country. Up to about 100 km a side.</p>
          <LiveNote>Live check, usually under a minute.</LiveNote>
          </OwnPlaceCheck>
          <RunError message={error} />
        </section>
        <section className="module-card" aria-label="Flood risk result">
          <h2>3. Result</h2>
          {busy ? (
            <RunProgress
              mode="floodrisk"
              box={box}
              steps={[
                { label: "Read the height of the land and of nearby streams (free global maps)", done: false },
                { label: "Read land cover and usual rainfall", done: false },
                { label: "Work out the chance for every 1 km of land", done: false },
              ]}
            />
          ) : !result ? (
            <p className="module-note">
              {readyOnly ? "Pick a ready place. Its saved result appears here." : selectedOption ? "Choose an area and press “Show flood risk”. The result appears here." : "Start by searching a country above the map."}
            </p>
          ) : (
            <div className="flood-risk-result">
              <p className={`flood-answer risk-${result.level}`}>
                <b>{result.title ?? `${result.level_label} flood risk`}.</b> {result.headline}
              </p>
              <h3>What this means</h3>
              <p>{result.meaning}</p>
              <ul className="risk-levels" aria-label="Share of land at each risk level">
                {result.levels
                  .slice()
                  .reverse()
                  .map((lv, i) => (
                    <li key={lv.id}>
                      <i style={{ background: lv.colour }} aria-hidden />
                      <span>
                        <b>{lv.label}</b> ({chance(lv, result.levels[result.levels.length - i])})
                      </span>
                      <strong>{pct(lv.share)}</strong>
                    </li>
                  ))}
              </ul>
              <p className="module-note">
                “Very high” means at least 8 in 10 such places flooded in past big floods; “medium” 2–5 in 10. {result.cells.toLocaleString()} land
                cells of about {result.cell_km} km; rivers, lakes and sea are left out.
              </p>
              {result.reasons.length > 0 && (
                <>
                  <h3>Main reasons</h3>
                  <ol className="flood-reasons-list">
                    {result.reasons.map((reason) => (
                      <li key={reason.feature}>
                        <b>{reason.label}</b>: {reason.area_value} here
                        {reason.region_value ? ` (typical: ${reason.region_value})` : ""}.{" "}
                        <span className={reason.direction === "raises" ? "flood-up" : "flood-down"}>
                          {reason.direction === "raises" ? "Raises" : "Lowers"} the risk
                        </span>
                      </li>
                    ))}
                  </ol>
                </>
              )}
              <h3>How reliable is it?</h3>
              {result.model.roc_auc_range && (
                <p>
                  Tested on regions it never learnt from ({testedIn(result.model)}): it ranks places that really flooded above dry ones
                  {" "}{pct(result.model.roc_auc_range[0])}–{pct(result.model.roc_auc_range[1])} of the time (50% would be guessing). Weakest in big
                  tropical wetland plains, where floods hide under grass and forest.
                </p>
              )}
              <h3>Please keep in mind</h3>
              <ul className="caveat-list">
                {result.caveats.map((caveat) => (
                  <li key={caveat}>{caveat}</li>
                ))}
              </ul>
            </div>
          )}
        </section>
      </div>
    </section>
  );
}
