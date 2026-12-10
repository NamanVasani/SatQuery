"use client";

import dynamic from "next/dynamic";
import { useState } from "react";
import { Crosshair, MapPin, PencilLine } from "lucide-react";
import { useSatQuery } from "@/components/satquery-provider";
import type { FieldBox } from "@/components/field-map";

const FieldMap = dynamic(() => import("@/components/field-map"), {
  ssr: false,
  loading: () => <div className="leaflet-root field-map map-loading">Loading map…</div>,
});

/** Square box of `metres` side centred on lon/lat. */
export function boxAround(lon: number, lat: number, metres: number): FieldBox {
  const dLat = metres / 2 / 110_574;
  const dLon = metres / 2 / (111_320 * Math.max(0.1, Math.cos((lat * Math.PI) / 180)));
  const r = (v: number) => Number(v.toFixed(5));
  return [r(lon - dLon), r(lat - dLat), r(lon + dLon), r(lat + dLat)];
}

export function boxSizeText(box: FieldBox) {
  const lat = (box[1] + box[3]) / 2;
  const w = (box[2] - box[0]) * 111_320 * Math.cos((lat * Math.PI) / 180);
  const h = (box[3] - box[1]) * 110_574;
  const fmt = (m: number) => (m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${Math.round(m)} m`);
  const hectares = (w * h) / 10_000;
  return `${fmt(w)} × ${fmt(h)} (${hectares >= 100 ? `${(hectares / 100).toFixed(1)} km²` : `${hectares.toFixed(1)} ha`})`;
}

export default function BoxPicker({
  box,
  setBox,
  sizes,
  maxDegrees,
  noun,
  overlay,
  disabled,
}: {
  box: FieldBox | null;
  setBox: (box: FieldBox | null) => void;
  sizes: { label: string; metres: number }[];
  maxDegrees: number;
  noun: string;
  overlay?: { png: string; bbox: FieldBox } | null;
  disabled?: boolean;
}) {
  const { bbox, hasSelectedLocation, place } = useSatQuery();
  const [drawing, setDrawing] = useState(false);
  const [size, setSize] = useState(sizes[0].metres);
  const [coords, setCoords] = useState("");
  const [problem, setProblem] = useState("");
  const centre: [number, number] = [(bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2];
  const accept = (next: FieldBox) => {
    if (next[2] - next[0] > maxDegrees || next[3] - next[1] > maxDegrees) {
      setProblem(`That box is too big for a ${noun} check. Draw a smaller one.`);
      return;
    }
    setProblem("");
    setBox(next);
  };
  const fromCoords = () => {
    const match = coords.match(/(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)/);
    if (!match) {
      setProblem("Type the centre as latitude, longitude — for example 23.0225, 72.5714.");
      return;
    }
    const lat = Number(match[1]);
    const lon = Number(match[2]);
    if (Math.abs(lat) > 90 || Math.abs(lon) > 180) {
      setProblem("Latitude must be between -90 and 90 and longitude between -180 and 180.");
      return;
    }
    accept(boxAround(lon, lat, size));
  };
  return (
    <div className="box-picker">
      <div className="box-picker-row">
        <label className="box-size">
          <span>Box size</span>
          <select value={size} onChange={(event) => setSize(Number(event.target.value))} disabled={disabled}>
            {sizes.map((item) => (
              <option key={item.metres} value={item.metres}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        <label className="box-coords">
          <span>Centre (lat, lon)</span>
          <input
            value={coords}
            onChange={(event) => setCoords(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") fromCoords();
            }}
            placeholder="23.0225, 72.5714"
            disabled={disabled}
          />
        </label>
        <button type="button" className="secondary-button" onClick={fromCoords} disabled={disabled}>
          <MapPin size={18} /> Use these
        </button>
      </div>
      <div className="box-picker-row">
        <button
          type="button"
          className="secondary-button"
          aria-pressed={drawing}
          onClick={() => setDrawing((value) => !value)}
          disabled={disabled}
        >
          <PencilLine size={18} /> {drawing ? "Tap two opposite corners…" : `Draw my ${noun} on the map`}
        </button>
        {hasSelectedLocation && (
          <button
            type="button"
            className="secondary-button"
            onClick={() => accept(boxAround(centre[0], centre[1], size))}
            disabled={disabled}
          >
            <Crosshair size={18} /> Centre of {place || "selected area"}
          </button>
        )}
      </div>
      <FieldMap
        box={box}
        start={box ?? boxAround(centre[0], centre[1], Math.max(size * 4, 2000))}
        drawing={drawing}
        onBox={(next) => {
          setDrawing(false);
          accept(next);
        }}
        overlay={overlay}
      />
      <p className="module-note">
        {box ? (
          <>
            <b>Chosen {noun}:</b> {boxSizeText(box)} · {box.map((v) => v.toFixed(4)).join(", ")}
          </>
        ) : (
          `Zoom the map to your ${noun}, press “Draw”, then tap one corner and the opposite corner.`
        )}
      </p>
      {problem && (
        <p className="api-error" role="alert">
          {problem}
        </p>
      )}
    </div>
  );
}
