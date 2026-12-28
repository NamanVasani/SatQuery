"use client";

import dynamic from "next/dynamic";
import { useEffect, useEffectEvent, useMemo, useRef, useState, type ReactNode } from "react";
import MapRow, { SelectedAreaSummary } from "@/components/map-row";
import { useSatQuery } from "@/components/satquery-provider";
import type { FieldBox } from "@/components/field-map";
import { fitSquare, placeName, regionFor } from "@/lib/square-area";
import { announceAreaPicked } from "@/lib/area-guard";
import { geometryBBox } from "@/lib/geography";
import {
  WORLD_VIEW,
  countryMainParts,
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

/**
 * Country-only area map for the PlacePicker modules (Optical, Change, Radar, Land cover, Night lights,
 * City report, My places, AI Query). Whole Earth until this page has a country; then only that country:
 * grey outside the border, panning kept inside, clicks outside refused. A click puts a SQUARE of the
 * chosen size there (10 km → 10 × 10 km), kept inside the chosen country, state or city. The chosen
 * place never changes on a click (no "nearest city" renaming). Each page keeps its own country.
 */
export default function AreaMap({
  before,
  top,
  wholeCountry = false,
  sea = false,
  readyOnly = false,
}: {
  before?: ReactNode;
  /** Phone only: the country search, shown right above the map. */
  top?: ReactNode;
  wholeCountry?: boolean;
  /** Ships and oil questions: the square may sit on the sea near the country. */
  sea?: boolean;
  /** Light server: this page has ready places only, so there is nothing to choose here (lib/ready.ts). */
  readyOnly?: boolean;
}) {
  const {
    bbox,
    pickBox,
    hasSelectedLocation,
    selectedOption,
    placeOptions,
    countryShapes,
    areaStates,
    status,
    place,
    readySize,
  } = useSatQuery();
  const busy = status === "searching";
  const [size, setSize] = useState(10_000);
  const [problem, setProblem] = useState("");
  // A ready place was picked (light server only): the size list shows its size.
  const [shownSize, setShownSize] = useState(readySize);
  if (readySize && readySize !== shownSize) {
    setShownSize(readySize);
    setProblem("");
    if (SIZES.some((item) => item.metres === readySize.metres)) setSize(readySize.metres);
  }
  // This page's country: the picked place's country, or (after a world search) the country under the
  // chosen box. A click can never switch it: squares are only placed with their centre inside it.
  const countryCode = useMemo(() => {
    if (selectedOption?.country) return selectedOption.country;
    if (!hasSelectedLocation) return "";
    return findCountry((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2, countryShapes);
  }, [selectedOption, hasSelectedLocation, bbox, countryShapes]);
  const countryOption =
    placeOptions.find(
      (option) => option.kind === "country" && option.country === countryCode,
    ) ?? null;
  const countryName =
    countryOption?.countryName ?? selectedOption?.countryName ?? "";
  const shape = countryCode ? (countryShapes[countryCode] ?? null) : null;
  const mainView = useMemo(
    () =>
      // First view: the main country, not its far-away islands (the Caribbean Netherlands, Hawaii, French Guiana).
      (shape ? ((countryMainParts(shape)?.box ?? geometryBBox(shape.coordinates)) as FieldBox | null) : null) ??
      (countryOption?.viewBounds as FieldBox | undefined) ??
      null,
    [shape, countryOption],
  );
  // The place's own sample box is not "your" square: it is never drawn or analysed as your area.
  const isSampleBox = Boolean(
    selectedOption &&
    selectedOption.bbox.every((value, index) => value === bbox[index]),
  );
  const box = hasSelectedLocation && !isSampleBox ? (bbox as FieldBox) : null;
  const view =
    selectedOption && selectedOption.kind !== "country"
      ? (selectedOption.viewBounds as FieldBox)
      : mainView;
  // Where the square must stay: the chosen city, state or country.
  const region = useMemo(
    () => regionFor(selectedOption, shape, countryName, areaStates as never, countryShapes, sea),
    [selectedOption, shape, countryName, areaStates, countryShapes, sea],
  );
  const placeLabel = selectedOption
    ? selectedOption.kind === "country"
      ? countryName || placeName(selectedOption)
      : `${placeName(selectedOption)}, ${selectedOption.countryName}`
    : place;

  // A square of `metres` side around lon/lat, inside the chosen place; the place name stays as chosen.
  const placeSquare = (lon: number, lat: number, metres: number) => {
    const fitted = fitSquare(lon, lat, metres, region);
    if ("problem" in fitted) {
      setProblem(fitted.problem);
      return false;
    }
    setProblem("");
    pickBox(fitted.box, placeLabel);
    announceAreaPicked();
    return true;
  };

  // A state or city was picked: its square (of the chosen size) goes at its centre at once.
  const autoPlaced = useRef("");
  const placeAtChosenPlace = useEffectEvent(() => {
    if (selectedOption?.kind === "country") autoPlaced.current = "";
    if (wholeCountry || !selectedOption || selectedOption.kind === "country" || !isSampleBox) return;
    const key = `${selectedOption.label}|${areaStates.length > 0}`;
    if (autoPlaced.current === key) return;
    autoPlaced.current = key;
    placeSquare(selectedOption.center[1], selectedOption.center[0], size);
  });
  useEffect(() => {
    placeAtChosenPlace();
  }, [selectedOption, isSampleBox, wholeCountry, areaStates.length]);

  const resize = (metres: number) => {
    setSize(metres);
    // Keep the square in step with the size choice, around the same centre.
    if (box) placeSquare((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, metres);
    else if (selectedOption && selectedOption.kind !== "country")
      placeSquare(selectedOption.center[1], selectedOption.center[0], metres);
  };
  const sizeLabel = SIZES.find((s) => s.metres === size)?.label ?? "";
  const side = readyOnly ? (
    <div className="box-picker area-map map-row-controls">
      {box ? <SelectedAreaSummary box={box} where={placeLabel} /> : <p className="module-note">The map shows the ready place you pick above.</p>}
    </div>
  ) : (
    <div className="box-picker area-map map-row-controls">
      {before}
      {wholeCountry ? (
        // Whole-country pages (Night lights): no square to place. The country or chosen state is analysed as it is.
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
            <span>Square size</span>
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
          <SelectedAreaSummary box={box} where={box ? placeLabel : ""} />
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
      {readyOnly ? (
        <p className="box-step-hint">{box ? `The square is ${placeLabel}.` : "Pick a ready place above to see it on the map."}</p>
      ) : !countryCode ? (
        <p className="box-step-hint">
          Step 1: type a country in the search box. The map then shows only that
          country.
        </p>
      ) : wholeCountry ? (
        <p className="box-step-hint">
          Showing {countryName || "the country"}. Pick a city in the list to
          focus on it, or zoom the map yourself.
        </p>
      ) : (
        <p className="box-step-hint">
          {sea
            ? `Click the sea, a port or a coast near ${region.name || "the country"}`
            : `Click inside ${region.name || "the country"}${selectedOption?.kind === "city" ? " (the dashed outline)" : ""}`}{" "}
          to put a {sizeLabel} × {sizeLabel} square there.
        </p>
      )}
      <FieldMap
        key={countryCode || "world"}
        box={wholeCountry ? null : box}
        start={mainView ?? box ?? WORLD_VIEW}
        fitToBox={false}
        drawing={false}
        satellite={false}
        onBox={() => undefined}
        country={shape}
        countryBounds={mainView}
        sea={sea}
        view={view}
        limitBox={!wholeCountry && selectedOption?.kind === "city" ? (selectedOption.viewBounds as FieldBox) : null}
        onPoint={
          busy || wholeCountry || readyOnly
            ? undefined
            : (lon, lat) => {
                if (!countryCode) {
                  setProblem(
                    "Choose a country first, then click your area on the map.",
                  );
                  return;
                }
                placeSquare(lon, lat, size);
              }
        }
        onOutside={() =>
          !readyOnly && setProblem(
            sea
              ? `That spot is too far out at sea. Click the sea within about 200 km of ${countryName || "the country"}.`
              : `That spot is outside ${countryName || "the chosen country"}. Click inside ${countryName || "the country"}, or change the country.`,
          )
        }
      />
    </div>
  );
  return <MapRow side={side} map={map} top={top} />;
}
