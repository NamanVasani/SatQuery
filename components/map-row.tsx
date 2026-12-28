"use client";

import { useState, type ReactNode } from "react";
import { MapPin } from "lucide-react";
import type { FieldBox } from "@/components/field-map";

/**
 * Row 1 of every map module: one full-width place box on top (country, square size, selected area,
 * and any location / state controls side by side), then the map, full width, below it.
 * On a phone the place box stacks its controls, and the map follows.
 */
export default function MapRow({
  side,
  map,
  top,
  label = "Choose the area",
}: {
  side: ReactNode;
  map: ReactNode;
  /** Phone only: shown right above the map (e.g. the country search), so step 1 sits next to the map. */
  top?: ReactNode;
  label?: string;
}) {
  return (
    <div className={top ? "map-row map-row-has-top" : "map-row"}>
      {top && <div className="map-row-top">{top}</div>}
      {side && (
        <section className="module-card map-row-side" aria-label={label}>
          {side}
        </section>
      )}
      <section className="module-card map-row-map" aria-label="Map">
        {map}
      </section>
    </div>
  );
}

const r5 = (value: number) => Number(value.toFixed(5));

/** "23.0225, 72.5714" → centre; "72.5, 23.0, 72.6, 23.1" → corners (west, south, east, north). */
export function parseCoordinates(text: string): { centre: [number, number] } | { box: FieldBox } | { problem: string } {
  const numbers = (text.match(/-?\d+(?:\.\d+)?/g) ?? []).map(Number);
  if (numbers.length === 2) {
    const [lat, lon] = numbers;
    if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return { problem: "Latitude must be between -90 and 90 and longitude between -180 and 180." };
    return { centre: [lon, lat] };
  }
  if (numbers.length === 4) {
    const [w, s, e, n] = numbers;
    if ([w, e].some((v) => Math.abs(v) > 180) || [s, n].some((v) => Math.abs(v) > 90))
      return { problem: "Corners are west, south, east, north: longitudes within ±180 and latitudes within ±90." };
    if (w >= e || s >= n) return { problem: "West must be smaller than east and south smaller than north." };
    return { box: [r5(w), r5(s), r5(e), r5(n)] };
  }
  return { problem: "Type the centre as latitude, longitude (for example 28.61, 77.21) or four corners as west, south, east, north." };
}

/**
 * Typed coordinates that stay in sync with the map: the fields show the current box, and typing
 * new numbers moves the box (centre keeps the chosen size; corners set the box exactly).
 */
export function CoordinateInputs({
  box,
  onCentre,
  onBox,
  onProblem,
  disabled,
}: {
  box: FieldBox | null;
  onCentre: (lon: number, lat: number) => void;
  onBox: (box: FieldBox) => void;
  onProblem: (problem: string) => void;
  disabled?: boolean;
}) {
  const [centreDraft, setCentreDraft] = useState<string | null>(null);
  const [cornerDraft, setCornerDraft] = useState<string | null>(null);
  const [shown, setShown] = useState(box);
  if (shown !== box) {
    // The box moved (map click, draw, size change): show its numbers again.
    setShown(box);
    setCentreDraft(null);
    setCornerDraft(null);
  }
  const centreText = centreDraft ?? (box ? `${((box[1] + box[3]) / 2).toFixed(4)}, ${((box[0] + box[2]) / 2).toFixed(4)}` : "");
  const cornerText = cornerDraft ?? (box ? box.map((v) => v.toFixed(4)).join(", ") : "");
  const applyCentre = () => {
    const parsed = parseCoordinates(centreText);
    if ("problem" in parsed) return onProblem(parsed.problem);
    if ("box" in parsed) return onBox(parsed.box);
    onCentre(parsed.centre[0], parsed.centre[1]);
  };
  const applyCorners = () => {
    const parsed = parseCoordinates(cornerText);
    if ("problem" in parsed) return onProblem(parsed.problem);
    if ("centre" in parsed) return onCentre(parsed.centre[0], parsed.centre[1]);
    onBox(parsed.box);
  };
  return (
    <div className="coordinate-inputs">
      <label>
        <span>Centre (latitude, longitude)</span>
        <span className="coordinate-input-row">
          <input
            value={centreText}
            onChange={(event) => setCentreDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                applyCentre();
              }
            }}
            placeholder="latitude, longitude"
            aria-label="Centre latitude and longitude"
            disabled={disabled}
          />
          <button type="button" className="secondary-button" onClick={applyCentre} disabled={disabled}>
            <MapPin size={18} aria-hidden="true" /> Go
          </button>
        </span>
      </label>
      <label>
        <span>Corners (west, south, east, north)</span>
        <span className="coordinate-input-row">
          <input
            value={cornerText}
            onChange={(event) => setCornerDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                applyCorners();
              }
            }}
            placeholder="west, south, east, north"
            aria-label="Box corners west, south, east, north"
            disabled={disabled}
          />
          <button type="button" className="secondary-button" onClick={applyCorners} disabled={disabled}>
            <MapPin size={18} aria-hidden="true" /> Go
          </button>
        </span>
      </label>
    </div>
  );
}

/** "Selected area": the square's size in km, its area in km², and the place it is in (no raw coordinates). */
export function SelectedAreaSummary({
  box,
  noun = "area",
  extra,
  smallBoxNote = true,
  where = "",
}: {
  box: FieldBox | null;
  noun?: string;
  extra?: ReactNode;
  /** Off for measurements of one field (farm health, crop map): a small box is the point there. */
  smallBoxNote?: boolean;
  /** The chosen place the square is inside ("India", "Gujarat, India"). */
  where?: string;
}) {
  if (!box) return <div className="selected-area-summary is-empty"><b>Selected {noun}</b><span>None yet: click the map to put a square there.</span></div>;
  const lat = (box[1] + box[3]) / 2;
  const w = (box[2] - box[0]) * 111_320 * Math.cos((lat * Math.PI) / 180);
  const h = (box[3] - box[1]) * 110_574;
  const km = (m: number) => (m >= 995 ? `${Number((m / 1000).toFixed(1))} km` : `${Math.round(m)} m`);
  const km2 = (w * h) / 1e6;
  return (
    <div className="selected-area-summary">
      <b>Selected {noun}</b>
      <dl>
        <dt>Square</dt>
        <dd>{km(w)} × {km(h)}</dd>
        <dt>Area</dt>
        <dd>{km2 >= 1 ? `${km2.toFixed(1)} km²` : `${km2.toFixed(3)} km² (${(km2 * 100).toFixed(1)} ha)`}</dd>
        {where && (
          <>
            <dt>Inside</dt>
            <dd>{where}</dd>
          </>
        )}
      </dl>
      {smallBoxNote && (w < 1990 || h < 1990) && (
        <p className="small-box-note">
          Small square: the satellite sees 10 m per pixel, so pictures of an area this small look soft.
          Choose 2 km or bigger for sharper pictures.
        </p>
      )}
      {extra}
    </div>
  );
}
