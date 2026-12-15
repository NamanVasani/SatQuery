"use client";

import dynamic from "next/dynamic";
import { useMemo, useState, type ReactNode } from "react";
import MapRow, {
  CoordinateInputs,
  SelectedAreaSummary,
} from "@/components/map-row";
import { PencilLine } from "lucide-react";
import { useSatQuery } from "@/components/satquery-provider";
import { boxAround } from "@/components/box-picker";
import type { FieldBox } from "@/components/field-map";
import { geometryBBox } from "@/lib/geography";
import {
  WORLD_VIEW,
  countryMainParts,
  boxOutsideCountry,
  findCountry,
} from "@/lib/country-shape";
import "@/app/farm-flood.css";

const FieldMap = dynamic(() => import("@/components/field-map"), {
  ssr: false,
  loading: () => (
    <div className="leaflet-root field-map map-loading">Loading map…</div>
  ),
});

const SIZES = [
  { label: "2 km", metres: 2_000 },
  { label: "5 km", metres: 5_000 },
  { label: "10 km", metres: 10_000 },
  { label: "20 km", metres: 20_000 },
  { label: "50 km", metres: 50_000 },
];
/** The satellite services take at most 2° × 2° (~220 km). */
const MAX_DEGREES = 2;

/**
 * Country-only area map for the PlacePicker modules (Optical, Change, Radar, Land cover, Night lights,
 * City report, My places, AI Query). Whole Earth until this page has a country; then only that country:
 * grey outside the border, panning kept inside, clicks outside refused. A click puts a box of the
 * chosen size there; "Draw" marks two corners. Each page keeps its own country (provider memory).
 */
export default function AreaMap({
  before,
  wholeCountry = false,
}: {
  before?: ReactNode;
  wholeCountry?: boolean;
}) {
  const {
    bbox,
    pickBox,
    hasSelectedLocation,
    selectedOption,
    placeOptions,
    countryShapes,
    status,
    describeBBox,
    place,
  } = useSatQuery();
  const busy = status === "searching";
  const [size, setSize] = useState(10_000);
  const [drawing, setDrawing] = useState(false);
  const [problem, setProblem] = useState("");
  // This page's country: the picked place's country, or (after typing "lat, lon" or a world search)
  // the country under the chosen box.
  const countryCode = useMemo(() => {
    if (selectedOption?.country) return selectedOption.country;
    if (!hasSelectedLocation) return "";
    return findCountry(
      (bbox[0] + bbox[2]) / 2,
      (bbox[1] + bbox[3]) / 2,
      countryShapes,
    );
  }, [selectedOption, hasSelectedLocation, bbox, countryShapes]);
  const countryOption =
    placeOptions.find(
      (option) => option.kind === "country" && option.country === countryCode,
    ) ?? null;
  const countryName =
    countryOption?.countryName ?? selectedOption?.countryName ?? "";
  const shape = countryCode ? (countryShapes[countryCode] ?? null) : null;
  const countryBounds = useMemo(
    () =>
      // The main country, not its far-away islands (the Caribbean Netherlands, Hawaii, French Guiana).
      (shape ? ((countryMainParts(shape)?.box ?? geometryBBox(shape.coordinates)) as FieldBox | null) : null) ??
      (countryOption?.viewBounds as FieldBox | undefined) ??
      null,
    [shape, countryOption],
  );
  // The country's own sample box is not "your" box: keep the whole-country view for it.
  const isSampleBox = Boolean(
    selectedOption &&
    selectedOption.bbox.every((value, index) => value === bbox[index]),
  );
  const box = hasSelectedLocation ? (bbox as FieldBox) : null;
  const view =
    selectedOption && selectedOption.kind !== "country"
      ? (selectedOption.viewBounds as FieldBox)
      : null;

  const accept = (next: FieldBox) => {
    if (next[2] - next[0] > MAX_DEGREES || next[3] - next[1] > MAX_DEGREES) {
      setProblem(
        "That box is bigger than the 2° (~220 km) satellite limit. Draw a smaller one.",
      );
      return;
    }
    const outside = boxOutsideCountry(next, shape, countryName);
    if (outside) {
      setProblem(outside);
      return;
    }
    setProblem("");
    // "Ahmedabad (અમદાવાદ), Gujarat, India", or "Area 12 km from Surat (સુરત), Gujarat, India".
    pickBox(next, describeBBox(next).label);
  };

  const resize = (metres: number) => {
    setSize(metres);
    // Keep the box in step with the size choice (your own box only, not a country sample box).
    if (box && !isSampleBox)
      accept(boxAround((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, metres));
  };
  const side = (
    <div className="box-picker area-map map-row-controls">
      {before}
      {wholeCountry ? (
        // Whole-country pages (Night lights): no box to place. The country or chosen state is analysed as it is.
        hasSelectedLocation && (
          <div className="selected-area-summary">
            <b>Selected area</b>
            <span>
              {isSampleBox && selectedOption?.kind === "country"
                ? `Whole of ${countryName || selectedOption.countryName}`
                : place}
            </span>
          </div>
        )
      ) : (
        <>
          <label className="box-size">
            <span>Box size (how big an area)</span>
            <select
              value={size}
              onChange={(event) => resize(Number(event.target.value))}
              disabled={busy}
            >
              {SIZES.map((item) => (
                <option key={item.metres} value={item.metres}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          <CoordinateInputs
            box={box && !isSampleBox ? box : null}
            disabled={busy}
            onProblem={setProblem}
            onBox={accept}
            onCentre={(lon, lat) => accept(boxAround(lon, lat, size))}
          />
          <button
            type="button"
            className="secondary-button"
            aria-pressed={drawing}
            onClick={() => setDrawing((value) => !value)}
            disabled={busy || !countryCode}
          >
            <PencilLine size={18} />{" "}
            {drawing
              ? "Tap two opposite corners on the map…"
              : "Draw my own corners"}
          </button>
          {wholeCountry && isSampleBox && selectedOption?.kind === "country" ? (
            <div className="selected-area-summary">
              <b>Selected area</b>
              <span>Whole of {countryName || selectedOption.countryName}</span>
            </div>
          ) : (
            <SelectedAreaSummary box={box} />
          )}
        </>
      )}
      {problem && (
        <p className="api-error" role="alert">
          {problem}
        </p>
      )}
    </div>
  );
  const map = (
    <div className="map-row-mapbox">
      {!countryCode ? (
        <p className="box-step-hint">
          Step 1: type a country in the search box. The map then shows only that
          country.
        </p>
      ) : wholeCountry ? (
        <p className="box-step-hint">
          Showing {countryName || "the country"}. Pick a city on the left to
          focus on it, or zoom the map yourself.
        </p>
      ) : (
        <p className="box-step-hint">
          Click inside {countryName || "the country"} to put a{" "}
          {SIZES.find((s) => s.metres === size)?.label} box there, or draw your
          own.
        </p>
      )}
      <FieldMap
        key={countryCode || "world"}
        box={wholeCountry ? null : box}
        start={countryBounds ?? (isSampleBox ? null : box) ?? WORLD_VIEW}
        fitToBox={false}
        drawing={drawing}
        satellite={false}
        onBox={(next) => {
          setDrawing(false);
          accept(next);
        }}
        country={shape}
        countryBounds={countryBounds}
        view={view}
        onPoint={
          busy || wholeCountry
            ? undefined
            : (lon, lat) => {
                if (!countryCode) {
                  setProblem(
                    "Choose a country first, then click your area on the map.",
                  );
                  return;
                }
                accept(boxAround(lon, lat, size));
              }
        }
        onOutside={() =>
          setProblem(
            `That spot is outside ${countryName || "the chosen country"}. Click inside the country, or change the country.`,
          )
        }
      />
    </div>
  );
  return <MapRow side={side} map={map} />;
}
