"use client";
// Rainy season (any country): the place's own wet season from usual monthly rain, then a radar check
// of how much land was under water at the end of its last rainy season compared with its dry season.
import { useEffect, useState, useRef } from "react";
import { AskedNote, askBox, useAskHandoff } from "@/components/ask-handoff";
import { CloudRain, ScanSearch } from "lucide-react";
import { Button } from "@/components/ui/button";
import BoxPicker from "@/components/box-picker";
import ReadyPlaces, { OwnPlaceCheck, RunError, useReadyOnly } from "@/components/ready-places";
import RunProgress from "@/components/run-progress";
import FloodResultView, { type FloodResult } from "@/components/flood-result";
import type { FieldBox } from "@/components/field-map";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { askForArea } from "@/lib/area-guard";
import { notifyOutput } from "@/components/module-jobs";
import { useSatQuery } from "@/components/satquery-provider";
import { COPERNICUS, NATURAL_EARTH } from "@/lib/reports";
import { lastSeasonEnd, seasonText, type Season } from "@/lib/rainy-season";
import "@/app/farm-flood.css";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const SIZES = [
  { label: "Town (5 km)", metres: 5000 },
  { label: "Area (10 km)", metres: 10000 },
  { label: "Wide area (20 km)", metres: 20000 },
  { label: "District part (40 km)", metres: 40000 },
];

export default function RainySeasonPage() {
  const { saveExtraReport, selectedOption } = useSatQuery();
  const readyOnly = useReadyOnly("/monsoon");
  const [box, setBox] = useState<FieldBox | null>(null);
  const [season, setSeason] = useState<Season | null>(null);
  const [seasonError, setSeasonError] = useState("");
  const [result, setResult] = useState<FloodResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!box) return;
    let active = true;
    const lon = (box[0] + box[2]) / 2;
    const lat = (box[1] + box[3]) / 2;
    apiFetch(`${API_URL}/api/flood-risk/season?lon=${lon.toFixed(4)}&lat=${lat.toFixed(4)}`)
      .then(async (response) => {
        const body: unknown = await response.json().catch(() => null);
        if (!response.ok) throw new Error(apiError(body, "The usual rain for this place could not be read."));
        if (active) {
          setSeason(body as Season);
          setSeasonError("");
        }
      })
      .catch((problem: Error) => {
        if (active) {
          setSeason(null);
          setSeasonError(problem.message);
        }
      });
    return () => {
      active = false;
    };
  }, [box]);

  // A ready place was picked: the end of the rainy season its saved result was measured for.
  const [savedEnd, setSavedEnd] = useState("");
  const seasonEnd = savedEnd || (season ? lastSeasonEnd(season.wet_months, new Date()) : "");

  const run = async () => {
    if (!box) return askForArea("Select your area on the map first: click inside your country on the map to put a square there, then press the button again.");
    if (busy || !season) return;
    setBusy(true);
    setError("");
    try {
      const [west, south, east, north] = box;
      const end = seasonEnd;
      const response = await apiFetch(`${API_URL}/api/analysis/flood-check`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ west, south, east, north, date_to: end, country: selectedOption?.country || undefined }),
        signal: AbortSignal.timeout(600_000),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiError(body, "The rainy-season check could not be completed. Please try again."));
      const flood = body as FloodResult;
      setResult(flood);
      notifyOutput("/monsoon");
      void saveExtraReport({
        module: "Rainy season floods",
        box,
        question: `How much land was under water at the end of the last rainy season (${seasonText(season.wet_months)})?`,
        answer: flood.answer,
        details: flood.notes,
        limitations: flood.limitations,
        credits: [COPERNICUS("Sentinel-1", ""), NATURAL_EARTH],
        images: { "Flood map": flood.flood_map_png },
      }).catch(() => setError("The result is shown, but it could not be saved to Reports."));
    } catch (problem) {
      const message =
        problem instanceof Error && problem.name !== "TimeoutError" ? problem.message : "The satellite service took too long. Please try again.";
      setError(message);
      notifyOutput("/monsoon", false, message);
    } finally {
      setBusy(false);
    }
  };

  const max = season ? Math.max(...season.monthly_rain_mm, 1) : 1;
  const [autoRun, setAutoRun] = useState(0);
  const asked = useAskHandoff("/monsoon", (a) => {
    setBox(askBox(a.plan.place, 10_000, 0.5));
    setResult(null);
    setAutoRun((n) => n + 1);
  });
  // Ask SatQuery handed over a place: run once the new box is on screen.
  const autoRunFn = useRef(run);
  useEffect(() => {
    autoRunFn.current = run;
  });
  const autoDone = useRef(0);
  useEffect(() => {
    if (!autoRun || !season || autoDone.current === autoRun) return;
    autoDone.current = autoRun;
    void autoRunFn.current();
  }, [autoRun, season]);

  return (
    <section className="module-page farm-flood-page">
      <header className="page-heading">
        <p>Rainy season{readyOnly ? "" : " · any country"}</p>
        <h1>Floods in the rainy season</h1>
        <span>
          Finds this place’s own rainy season from its usual monthly rain, then measures with radar how much land was under water at the end of
          the last rainy season, compared with its dry season.
        </span>
      </header>
      <AskedNote asked={asked} />
      <ReadyPlaces
        page="/monsoon"
        busy={busy}
        onPick={(ready) => {
          setBox([...ready.box!]);
          setSavedEnd(ready.date_to ?? "");
          setSeason(null);
          setResult(null);
          setAutoRun((n) => n + 1);
        }}
      />
      <div className="farm-flood-grid">
        <BoxPicker
          box={box}
          focusBox={asked || savedEnd ? box : null}
          setBox={(next) => {
            setSavedEnd("");
            setBox(next);
            setResult(null);
            if (!next) setSeason(null);
          }}
          sizes={SIZES}
          defaultSize={10000}
          maxDegrees={0.5}
          noun="area"
          overlay={result ? { png: result.flood_map_png, bbox: result.bbox } : null}
          disabled={busy}
          readyOnly={readyOnly}
        />
        <section className="module-card farm-flood-run">
          <h2>2. This place’s seasons</h2>
          {!box ? (
            <p className="module-note">{readyOnly ? "Pick a ready place to see its usual rain month by month." : "Pick an area to see its usual rain month by month."}</p>
          ) : seasonError ? (
            <p className="api-error" role="alert">{seasonError}</p>
          ) : !season ? (
            <p className="module-note">Reading the usual rain…</p>
          ) : (
            <div className="season-block">
              <p>
                <b>Rainy season: {seasonText(season.wet_months)}</b> ({Math.round(season.wet_share * 100)}% of the year’s {season.annual_rain_mm.toLocaleString()} mm).
                Dry season: {seasonText(season.dry_months)}.
              </p>
              {!season.seasonal && (
                <p className="module-note">
                  Rain here is {season.annual_rain_mm < 100 ? "very low all year" : "spread over the year"}, so there is no clear rainy season. The check still
                  compares the wettest months with the driest.
                </p>
              )}
              <ol className="rain-bars" aria-label="Usual rain per month">
                {season.monthly_rain_mm.map((mm, i) => (
                  <li key={MONTHS[i]} data-wet={season.wet_months.includes(i + 1) || undefined}>
                    <span className="rain-col">
                      <span className="rain-bar" style={{ height: `${Math.max(2, (mm / max) * 100)}%` }} />
                    </span>
                    <b>{MONTHS[i]}</b>
                    <small>{mm} mm</small>
                  </li>
                ))}
              </ol>
              <p className="module-note">{season.source}.</p>
            </div>
          )}
          <OwnPlaceCheck page="/monsoon" busy={busy}>
          <Button className="run-button" onClick={() => void run()} disabled={busy || (Boolean(box) && !season)}>
            {busy ? (
              <>
                <ScanSearch className="animate-pulse" /> Comparing radar pictures…
              </>
            ) : (
              <>
                <CloudRain /> Check the last rainy season
              </>
            )}
          </Button>
          {season && <p className="module-note">Uses radar passes from the last 24 days up to {seasonEnd}.</p>}
          </OwnPlaceCheck>
          <RunError message={error} />
        </section>
        <section className="module-card" aria-label="Rainy season result">
          <h2>3. Result</h2>
          {busy ? (
            <RunProgress
              mode="flood"
              box={box}
              steps={[
                { label: "Find radar passes at the end of the last rainy season", done: false },
                { label: "Find a radar picture from the dry season", done: false },
                { label: "Compare the two and mask hills, towns and forests", done: false },
                { label: "Make the Full HD flood map", done: false },
              ]}
            />
          ) : !result ? (
            <p className="module-note">
              {readyOnly ? "Pick a ready place. Its saved result appears here." : selectedOption ? "Choose an area and press “Check the last rainy season”. The result appears here." : "Start by searching a country above the map."}
            </p>
          ) : (
            <FloodResultView result={result} />
          )}
        </section>
      </div>
    </section>
  );
}
