"use client";

import dynamic from "next/dynamic";
import { useEffect, useId, useMemo, useState, type ReactNode } from "react";
import { Crosshair, PencilLine, Search } from "lucide-react";
import MapRow, { CoordinateInputs, SelectedAreaSummary } from "@/components/map-row";
import { useSatQuery } from "@/components/satquery-provider";
import type { FieldBox } from "@/components/field-map";
import { geometryBBox, mainlandBBox } from "@/lib/geography";
import { WORLD_VIEW, boxOutsideCountry } from "@/lib/country-shape";
import { savedRegion } from "@/lib/module-location";
import { API_URL, apiFetch } from "@/lib/api";
import { englishOnly } from "@/lib/local-names";
import { boxTooBig } from "@/lib/area-guard";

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

/** A view at least `span` degrees wide (very small views have no map tiles). */
function atLeast(box: FieldBox, span: number): FieldBox {
  const [w, s, e, n] = box;
  const cx = (w + e) / 2, cy = (s + n) / 2;
  const hx = Math.max(e - w, span) / 2, hy = Math.max(n - s, span) / 2;
  return [cx - hx, cy - hy, cx + hx, cy + hy];
}

/** The box with room around it (three times its size), so the map shows where it sits. */
function widen(box: FieldBox): FieldBox {
  const dx = box[2] - box[0];
  const dy = box[3] - box[1];
  return [box[0] - dx, box[1] - dy, box[2] + dx, box[3] + dy];
}

export function boxSizeText(box: FieldBox) {
  const lat = (box[1] + box[3]) / 2;
  const w = (box[2] - box[0]) * 111_320 * Math.cos((lat * Math.PI) / 180);
  const h = (box[3] - box[1]) * 110_574;
  const fmt = (m: number) => (m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${Math.round(m)} m`);
  const hectares = (w * h) / 10_000;
  return `${fmt(w)} × ${fmt(h)} (${hectares >= 100 ? `${(hectares / 100).toFixed(1)} km²` : `${hectares.toFixed(1)} ha`})`;
}

const clean = (label: string) => label.replace(/ — (country|state\/province|city)$/, "");

export default function BoxPicker({
  box,
  setBox,
  sizes,
  defaultSize,
  maxDegrees,
  noun,
  overlay,
  disabled,
  mapExtra,
  smallBoxNote = true,
  focusBox = null,
}: {
  box: FieldBox | null;
  setBox: (box: FieldBox | null) => void;
  sizes: { label: string; metres: number }[];
  /** Box side (metres) used for a click on the map until the person picks another size. */
  defaultSize?: number;
  maxDegrees: number;
  noun: string;
  overlay?: { png: string; bbox: FieldBox } | null;
  disabled?: boolean;
  /** Shown under the map (e.g. the result legend). */
  mapExtra?: ReactNode;
  /** The "small box looks soft" hint; off where a single field is the normal choice. */
  smallBoxNote?: boolean;
  /** Zoom the map to this box (a place Ask SatQuery handed over). */
  focusBox?: FieldBox | null;
}) {
  const { bbox, hasSelectedLocation, place, setPlace, placeOptions, resolvePlace, selectedOption, countryShapes } = useSatQuery();
  const listId = useId();
  const [drawing, setDrawing] = useState(false);
  const [size, setSize] = useState(defaultSize ?? sizes[0].metres);
  const [problem, setProblem] = useState("");
  // This page's own country (never shared with other modules).
  const countryCode = selectedOption?.country ?? "";
  const countryOption = placeOptions.find((option) => option.kind === "country" && option.country === countryCode) ?? null;
  // What is typed in the country box; null shows this page's chosen country.
  const [countryDraft, setCountryDraft] = useState<string | null>(null);
  const countryText = countryDraft ?? (countryOption ? clean(countryOption.label) : "");
  const countries = useMemo(
    () => placeOptions.filter((option) => option.kind === "country").sort((a, b) => a.label.localeCompare(b.label)),
    [placeOptions],
  );
  const states = useMemo(
    () =>
      countryCode
        ? placeOptions
            .filter((option) => option.kind === "state" && option.country === countryCode)
            .sort((a, b) => a.label.localeCompare(b.label))
        : [],
    [placeOptions, countryCode],
  );
  const shape = countryCode ? (countryShapes[countryCode] ?? null) : null;
  const countryName = countryOption ? clean(countryOption.label) : "";
  const countryBounds = useMemo(
    () => (shape ? (geometryBBox(shape.coordinates) as FieldBox | null) : null) ?? (countryOption?.viewBounds as FieldBox | undefined) ?? null,
    [shape, countryOption],
  );
  const mainBounds = useMemo(() => (shape ? (mainlandBBox(shape) as FieldBox | null) : null), [shape]);
  // Countries without a built-in state list: states / provinces come from the server's offline outlines.
  const [apiRegions, setApiRegions] = useState<{ code: string; regions: { name: string; bbox: FieldBox }[] } | null>(null);
  const [regionPick, setRegionPick] = useState<{ code: string; name: string; bbox: FieldBox } | null>(null);
  const needApiRegions = Boolean(countryCode) && placeOptions.length > 0 && states.length === 0;
  useEffect(() => {
    if (!needApiRegions || apiRegions?.code === countryCode) return;
    let active = true;
    apiFetch(`${API_URL}/api/places/regions/${countryCode}`)
      .then((response) => (response.ok ? (response.json() as Promise<{ regions?: { name: string; bbox: FieldBox }[] }>) : null))
      .then((body) => {
        if (active) setApiRegions({ code: countryCode, regions: body?.regions ?? [] });
      })
      .catch(() => {
        if (active) setApiRegions({ code: countryCode, regions: [] });
      });
    return () => {
      active = false;
    };
  }, [needApiRegions, countryCode, apiRegions]);
  const extraRegions = needApiRegions && apiRegions?.code === countryCode ? apiRegions.regions : [];
  const countryLabel = countryOption ? clean(countryOption.label) : "";
  // A state picked this visit, or (after a reload) the one saved in this page's place text.
  const pickedRegion =
    regionPick?.code === countryCode
      ? regionPick
      : (() => {
          const saved = savedRegion(extraRegions, place, countryLabel);
          return saved ? { code: countryCode, ...saved } : null;
        })();
  const regionView =
    selectedOption && selectedOption.kind !== "country" ? (selectedOption.viewBounds as FieldBox) : (pickedRegion?.bbox ?? null);

  const centre: [number, number] = [(bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2];
  const [typedView, setTypedView] = useState<FieldBox | null>(null);
  const accept = (next: FieldBox): boolean => {
    if (boxTooBig(next, maxDegrees)) {
      setProblem(`That box is too big for ${/^[aeiou]/i.test(noun) ? "an" : "a"} ${noun} check. Draw a smaller one.`);
      return false;
    }
    const outside = boxOutsideCountry(next, shape, countryName);
    if (outside) {
      setProblem(outside);
      return false;
    }
    setProblem("");
    setBox(next);
    return true;
  };
  const chooseCountry = (text: string) => {
    setTypedView(null);
    const typed = text.trim().toLocaleLowerCase();
    // "India" and "India (भारत)" both pick India.
    const match = countries.find((option) => [clean(option.label), englishOnly(clean(option.label))].some((name) => name.toLocaleLowerCase() === typed));
    if (!match) {
      if (text.trim()) setProblem("Pick a country from the list.");
      return;
    }
    setProblem("");
    setCountryDraft(null);
    if (match.country !== countryCode) setBox(null);
    resolvePlace(match.label, true);
  };
  const sizeSelect = (
    <label className="box-size">
      <span>Box size (how big an area)</span>
      <select
        value={size}
        onChange={(event) => {
          const metres = Number(event.target.value);
          setSize(metres);
          // Resize the box already placed, around the same centre.
          if (box) accept(boxAround((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, metres));
        }}
        disabled={disabled}
      >
        {sizes.map((item) => (
          <option key={item.metres} value={item.metres}>
            {item.label}
          </option>
        ))}
      </select>
    </label>
  );
  const side = (
    <div className="box-picker map-row-controls">
      <label className="box-country">
        <span>Country</span>
        <span className="box-country-input">
          <Search size={18} aria-hidden="true" />
          <input
            list={listId}
            value={countryText}
            onChange={(event) => {
              setCountryDraft(event.target.value);
              if (countries.some((option) => clean(option.label) === event.target.value)) chooseCountry(event.target.value);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                chooseCountry(event.currentTarget.value);
              }
            }}
            placeholder={countries.length ? "Search a country" : "Loading countries…"}
            aria-label={`Country for this ${noun} check`}
            disabled={disabled}
          />
        </span>
        <datalist id={listId}>
          {countries.map((option) => (
            <option key={option.label} value={clean(option.label)}>
              {clean(option.label)}
            </option>
          ))}
        </datalist>
      </label>
      {countryCode && extraRegions.length > 0 && (
        <label className="box-state">
          <span>State / province (optional)</span>
          <select
            value={pickedRegion?.name ?? ""}
            onChange={(event) => {
              const region = extraRegions.find((item) => item.name === event.target.value);
              setRegionPick(region ? { code: countryCode, ...region } : null);
              setTypedView(null);
              setPlace(region ? `${region.name}, ${countryName}` : countryName);
            }}
            disabled={disabled}
          >
            <option value="">Whole {countryName}</option>
            {extraRegions.map((item) => (
              <option key={item.name} value={item.name}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
      )}
      {countryCode && states.length > 0 && (
        <label className="box-state">
          <span>State / region (optional)</span>
          <select
            value={selectedOption?.kind === "state" ? selectedOption.label : ""}
            onChange={(event) => {
              setTypedView(null);
              resolvePlace(event.target.value || countryOption?.label || "");
            }}
            disabled={disabled}
          >
            <option value="">Whole {countryName}</option>
            {states.map((option) => (
              <option key={option.label} value={option.label}>
                {clean(option.label).replace(`, ${option.countryName}`, "")}
              </option>
            ))}
          </select>
        </label>
      )}
      {sizeSelect}
      <CoordinateInputs
        box={box}
        disabled={disabled}
        onProblem={setProblem}
        onBox={(next) => {
          // Typed numbers: the box may be off screen, so zoom to it (a map click keeps the user's zoom).
          if (accept(next)) setTypedView(widen(next));
        }}
        onCentre={(lon, lat) => {
          const next = boxAround(lon, lat, size);
          if (accept(next)) setTypedView(widen(next));
        }}
      />
      <button
        type="button"
        className="secondary-button"
        aria-pressed={drawing}
        onClick={() => setDrawing((value) => !value)}
        disabled={disabled}
      >
        <PencilLine size={18} /> {drawing ? "Tap two opposite corners on the map…" : `Draw my own ${noun} corners`}
      </button>
      {hasSelectedLocation && selectedOption?.kind !== "country" && (
        <button
          type="button"
          className="secondary-button"
          onClick={() => accept(boxAround(centre[0], centre[1], size))}
          disabled={disabled}
        >
          <Crosshair size={18} /> Centre of {place || "selected area"}
        </button>
      )}
      <SelectedAreaSummary box={box} noun={noun} smallBoxNote={smallBoxNote} />
      {problem && (
        <p className="api-error" role="alert">
          {problem}
        </p>
      )}
    </div>
  );
  const map = (
    <div className="map-row-mapbox">
      {!countryCode && (
        <p className="box-step-hint">Step 1: choose the country for this {noun} check. The map then shows only that country.</p>
      )}
      {countryCode && !box && (
        <p className="box-step-hint">
          Zoom in and click your {noun} inside {countryName}. A box of the chosen size appears around the spot.
        </p>
      )}
      {countryCode && box && (
        <p className="box-step-hint">Click elsewhere to move the {noun}, change the box size, or draw your own corners.</p>
      )}
      <FieldMap
        key={countryCode || "world"}
        box={box}
        // Before a country is chosen: the whole Earth, not a zoomed-in sample farm.
        start={box ?? countryBounds ?? (countryCode ? boxAround(centre[0], centre[1], Math.max(size * 4, 2000)) : WORLD_VIEW)}
        drawing={drawing}
        onBox={(next) => {
          setDrawing(false);
          accept(next);
        }}
        overlay={overlay}
        country={shape}
        countryBounds={countryBounds}
        view={typedView ?? (focusBox ? atLeast(widen(focusBox), 0.06) : null) ?? regionView ?? mainBounds}
        onPoint={
          disabled
            ? undefined
            : (lon, lat) => {
                if (!countryCode) {
                  setProblem(`Choose a country first, then click your ${noun} on the map.`);
                  return;
                }
                accept(boxAround(lon, lat, size));
              }
        }
        onOutside={() => setProblem(`That spot is outside ${countryName || "the chosen country"}. Click inside the country, or change the country.`)}
      />
      {mapExtra}
    </div>
  );
  return <MapRow side={side} map={map} label={`Choose your ${noun}`} />;
}
