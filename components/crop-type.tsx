"use client";
// Which crop grows here? Worldwide crop map for a field or a farming area (country -> state -> area -> run).
import { useEffect, useMemo, useState, useRef } from "react";
import { AskedNote, askBox, useAskHandoff } from "@/components/ask-handoff";
import { ScanSearch, Wheat } from "lucide-react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import BoxPicker from "@/components/box-picker";
import ReadyPlaces, { LiveNote, OwnPlaceCheck, RunError, useReadyOnly } from "@/components/ready-places";
import RunProgress from "@/components/run-progress";
import type { FieldBox } from "@/components/field-map";
import { notifyOutput } from "@/components/module-jobs";
import { useSatQuery } from "@/components/satquery-provider";
import { askForArea } from "@/lib/area-guard";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { COPERNICUS, NATURAL_EARTH } from "@/lib/reports";
import { CROP_LIMITS, centreText, cropHeadline, reliabilityText, type CropShare, type Reliability } from "@/lib/crop-map";
import "@/app/farm-flood.css";

type Probability = { class: string; label: string; short?: string; probability: number; tested: boolean };
type CropResult = {
  bbox: FieldBox;
  months: string[];
  month_labels: string[];
  pixel_size_m: number;
  area_mode: boolean;
  farmland_share: number | null;
  classified_share: number;
  map_png: string;
  shares: CropShare[];
  unsure_share: number;
  centre: {
    probabilities: Probability[];
    sure: boolean;
    curve: (number | null)[];
    reasons?: string[];
    confidence?: number;
    top3_probability?: number;
  } | null;
  curve: (number | null)[];
  season: string;
  local_mix: { crop: string; ha_per_km2: number }[];
  provider: string;
  near_training?: boolean;
  reliability?: Reliability | null;
  timings?: { total_s?: number; from_cache?: boolean };
};

type CountryScore = {
  name: string;
  regions: string[];
  model: {
    fields: number;
    accuracy: number;
    macro_f1: number;
    top3_accuracy?: number;
    answered_share?: number;
    answered_accuracy?: number | null;
  };
  local_mix_baseline: { accuracy: number };
  new_place_same_country?: { accuracy: number; top3_accuracy?: number };
};
type Card = {
  training_fields: number;
  per_country: Record<string, CountryScore>;
  country_mean_accuracy: number;
  new_place_mean_accuracy?: number;
};

const SIZES = [
  { label: "One field (300 m)", metres: 300 },
  { label: "A farm (1 km)", metres: 1000 },
  { label: "Village farmland (2 km)", metres: 2000 },
  { label: "Farming area (5 km)", metres: 5000 },
  { label: "Farming area (10 km)", metres: 10000 },
  { label: "Farming district (20 km)", metres: 20000 },
  { label: "Farming district (30 km)", metres: 30000 },
];
const pct = (v: number) => `${Math.round(v * 100)}%`;
const THIS_YEAR = new Date().getFullYear();

export default function CropType() {
  const { saveExtraReport, selectedOption } = useSatQuery();
  const readyOnly = useReadyOnly("/crop-type");
  const [box, setBox] = useState<FieldBox | null>(null);
  const [year, setYear] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<CropResult | null>(null);
  const [card, setCard] = useState<Card | null>(null);

  useEffect(() => {
    apiFetch(`${API_URL}/api/crop-map/model`)
      .then(async (response) => (response.ok ? setCard((await response.json()) as Card) : null))
      .catch(() => null);
  }, []);

  const run = async () => {
    if (!box) return askForArea("Select your area on the map first: click inside your country on the map to put a square there, then press the button again.");
    if (busy) return;
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const [west, south, east, north] = box;
      const response = await apiFetch(`${API_URL}/api/crop-map/area`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ west, south, east, north, year, country: selectedOption?.country || undefined }),
        signal: AbortSignal.timeout(300_000),
      });
      const body: unknown = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiError(body, "The crop map could not be made. Please try again."));
      const crops = body as CropResult;
      setResult(crops);
      notifyOutput("/crop-type");
      // Nothing mapped is not a finding ("no crop grows here"), so it is not kept as a report.
      if (crops.shares.length === 0 && crops.unsure_share === 0) return;
      void saveExtraReport({
        module: "Crop type",
        box,
        question: `Which crops grow here (${year ? `January to December ${year}` : "last 12 months"})?`,
        answer: cropHeadline(crops.shares, crops.unsure_share, crops.area_mode),
        details: [
          ...crops.shares.map((s) => `${s.label}: ${pct(s.share)} of the farmland`),
          ...(crops.unsure_share > 0 ? [`Not sure: ${pct(crops.unsure_share)}`] : []),
          crops.season,
        ].filter(Boolean),
        limitations: CROP_LIMITS,
        credits: [
          COPERNICUS("Sentinel-2", year ? String(year) : "", crops.provider),
          "Farmland: ESA WorldCover 2021 (CC BY 4.0). Local crop mix: CROPGRIDS v1.08 (CC BY 4.0).",
          NATURAL_EARTH,
        ],
        images: { "Crop map": crops.map_png },
      }).catch(() => setError("The result is shown, but it could not be saved to Reports."));
    } catch (err) {
      const message = err instanceof Error && err.name !== "TimeoutError" ? err.message : "This took too long. Please try again.";
      setError(message);
      notifyOutput("/crop-type", false, message);
    } finally {
      setBusy(false);
    }
  };

  const chartData = useMemo(
    () =>
      result
        ? result.month_labels.map((label, i) => ({ month: label, farmland: result.curve[i], field: result.centre?.curve[i] ?? null }))
        : [],
    [result],
  );

  const [autoRun, setAutoRun] = useState(0);
  // A ready place was picked: the map zooms to it.
  const [focus, setFocus] = useState(false);
  const asked = useAskHandoff("/crop-type", (a) => {
    setBox(askBox(a.plan.place, 5_000, 0.3));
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
    <section className="module-page farm-flood-page crop-page">
      <header className="page-heading">
        <p>Satellite pictures{readyOnly ? "" : " · any country"}</p>
        <h1>Which crop grows here?</h1>
        <span>
          Pick a country, then one field or a whole farming area (up to 30 km). We read twelve monthly satellite pictures,
          follow how green each spot gets month by month, and map which crop each part of the farmland most likely grows.
        </span>
      </header>
      <AskedNote asked={asked} />
      <ReadyPlaces
        page="/crop-type"
        busy={busy}
        onPick={(ready) => {
          setBox([...ready.box!]);
          setYear(ready.year ?? null);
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
          defaultSize={5000}
          maxDegrees={0.3}
          noun="farm"
          overlay={result ? { png: result.map_png, bbox: result.bbox } : null}
          disabled={busy}
          readyOnly={readyOnly}
          smallBoxNote={false}
          mapExtra={
            result && (
              <div className="map-legend">
                {result.shares.map((s) => (
                  <span key={s.class}>
                    <i style={{ background: s.colour }} /> {s.short}
                  </span>
                ))}
                {result.unsure_share >= 0.005 && (
                  <span>
                    <i style={{ background: "rgba(60,60,60,.6)" }} /> Not sure
                  </span>
                )}
              </div>
            )
          }
        />
        <section className="module-card farm-flood-run">
          <h2>2. Which year</h2>
          <OwnPlaceCheck page="/crop-type" busy={busy}>
          <div className="box-picker-row">
            <label className="box-size">
              <span>Twelve months to read</span>
              <select
                value={year ?? ""}
                onChange={(event) => setYear(event.target.value ? Number(event.target.value) : null)}
                disabled={busy}
              >
                <option value="">Last 12 months</option>
                {Array.from({ length: THIS_YEAR - 2019 }, (_, i) => THIS_YEAR - 1 - i).map((y) => (
                  <option key={y} value={y}>
                    January to December {y}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <Button className="run-button" onClick={() => void run()} disabled={busy}>
            {busy ? (
              <>
                <ScanSearch className="animate-pulse" /> Reading twelve months…
              </>
            ) : (
              <>
                <Wheat /> Find the crops
              </>
            )}
          </Button>
          <p className="module-note">
            Twelve months always hold the main growing season, whatever the hemisphere or climate. For boxes over about 2.5 km
            only farmland is mapped (towns, forest and water are left out).
          </p>
          <LiveNote>Live check, usually about a minute.</LiveNote>
          </OwnPlaceCheck>
          <RunError message={error} />
        </section>
        <section className="module-card" aria-label="Crop result" aria-live="polite">
          <h2>3. Crops</h2>
          {busy ? (
            <RunProgress
              mode="crop"
              box={box}
              steps={[
                { label: "Find the clearest satellite picture of each of the 12 months", done: false },
                { label: "Read the ESA farmland map and the local crop mix", done: false },
                { label: "Give every farmland pixel its most likely crop", done: false },
                { label: "Make the Full HD crop map", done: false },
              ]}
            />
          ) : !result ? (
            <p className="module-note">{readyOnly ? "Pick a ready place. Its saved result appears here." : "Choose your area and press “Find the crops”. The crop map and the answer appear here."}</p>
          ) : (
            <>
              <p className="flood-answer">{cropHeadline(result.shares, result.unsure_share, result.area_mode)}</p>
              {result.shares.length > 0 && (
                <ul className="crop-shares">
                  {result.shares.map((s) => (
                    <li key={s.class}>
                      <span>{s.label}</span>
                      <span className="crop-bar">
                        <i style={{ width: pct(s.share), background: s.colour }} />
                      </span>
                      <b>{pct(s.share)}</b>
                    </li>
                  ))}
                  {result.unsure_share >= 0.005 && (
                    <li>
                      <span>Not sure (no crop is likely enough)</span>
                      <span className="crop-bar">
                        <i style={{ width: pct(result.unsure_share), background: "#555" }} />
                      </span>
                      <b>{pct(result.unsure_share)}</b>
                    </li>
                  )}
                </ul>
              )}
              {result.centre && (
                <p className={result.centre.sure ? "crop-centre-answer" : "crop-centre-answer crop-centre-unsure"}>
                  {centreText(result.centre.probabilities, result.centre.sure, result.area_mode, result.centre.reasons)}
                </p>
              )}
              {result.reliability && <p className="module-note">{reliabilityText(result.reliability)}</p>}
              <h3>What this means</h3>
              <ul className="advice-list">
                {result.season && <li>{result.season}</li>}
                {result.local_mix.length > 0 && (
                  <li>
                    Around here farmers mostly grow {result.local_mix.map((m) => m.crop.toLowerCase()).join(", ")} (world crop map
                    CROPGRIDS, about 2020). The answer uses this as a hint, together with the month-by-month greenness of each spot.
                  </li>
                )}
                {result.farmland_share !== null && (
                  <li>{pct(result.farmland_share)} of this box is farmland on the ESA WorldCover 2021 map; only that part is mapped.</li>
                )}
                <li>Each square on the map is {result.pixel_size_m} m. Mixed or very small fields can get the crop of their neighbours.</li>
              </ul>
              <h3>Greenness month by month</h3>
              <div className="crop-chart-box" aria-label="Median greenness of the farmland and of the centre field for each month">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={chartData} margin={{ top: 10, right: 20, bottom: 10, left: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="month" tick={{ fontSize: 16 }} />
                    <YAxis domain={[0, 1]} tick={{ fontSize: 16 }} />
                    <Tooltip contentStyle={{ fontSize: 16 }} formatter={(v) => (typeof v === "number" ? v.toFixed(2) : "cloudy")} />
                    <Line type="monotone" dataKey="farmland" name="All farmland (median)" stroke="#2f9e44" strokeWidth={3} dot connectNulls />
                    {result.area_mode && (
                      <Line type="monotone" dataKey="field" name="Centre field" stroke="#d9480f" strokeWidth={2} strokeDasharray="6 4" dot connectNulls />
                    )}
                  </LineChart>
                </ResponsiveContainer>
              </div>
              <h3>How reliable is it?</h3>
              {card ? (
                <>
                  <p className="crop-warning">
                    Weak: treat the map as a rough first guess. Tested on {card.training_fields.toLocaleString("en-GB")} surveyed fields in{" "}
                    {Object.keys(card.per_country).length} countries. In a new area of a country it has fields from, it named the right crop
                    for about <b>{pct(card.new_place_mean_accuracy ?? 0)}</b> of fields (average of the countries); in a country it has never
                    seen, only about <b>{pct(card.country_mean_accuracy)}</b>.
                  </p>
                  <div className="data-table">
                    <table>
                      <thead>
                        <tr>
                          <th>Country (left out of training)</th>
                          <th>Fields</th>
                          <th>Right crop, new area</th>
                          <th>Right crop, country never seen</th>
                          <th>Right crop in top 3, country never seen</th>
                          <th>When it named a crop (country never seen)</th>
                          <th>Just guessing the local main crop</th>
                        </tr>
                      </thead>
                      <tbody>
                        {Object.entries(card.per_country).map(([code, c]) => (
                          <tr key={code}>
                            <td>{c.name}</td>
                            <td>{c.model.fields.toLocaleString("en-GB")}</td>
                            <td>{c.new_place_same_country ? pct(c.new_place_same_country.accuracy) : "—"}</td>
                            <td>{pct(c.model.accuracy)}</td>
                            <td>{c.model.top3_accuracy !== undefined ? pct(c.model.top3_accuracy) : "—"}</td>
                            <td>
                              {c.model.answered_accuracy !== undefined && c.model.answered_accuracy !== null
                                ? `right ${pct(c.model.answered_accuracy)} (named one for ${pct(c.model.answered_share ?? 0)})`
                                : "never sure enough"}
                            </td>
                            <td>{pct(c.local_mix_baseline.accuracy)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              ) : (
                <p className="module-note">The accuracy table could not be loaded.</p>
              )}
              <h3>Please keep in mind</h3>
              <ul className="caveat-list">
                {CROP_LIMITS.map((item) => (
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
