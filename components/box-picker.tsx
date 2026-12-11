"use client";

import dynamic from "next/dynamic";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Crosshair, MapPin, PencilLine, Search } from "lucide-react";
import { useSatQuery } from "@/components/satquery-provider";
import type { FieldBox } from "@/components/field-map";
import { geometryBBox } from "@/lib/geography";
import { WORLD_VIEW, boxOutsideCountry } from "@/lib/country-shape";
import { savedRegion } from "@/lib/module-location";
import { API_URL, apiFetch } from "@/lib/api";
import { englishOnly } from "@/lib/local-names";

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

const BOX_STORAGE_PREFIX = "satquery.box.v1:";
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
}) {
  const { bbox, hasSelectedLocation, place, setPlace, placeOptions, resolvePlace, selectedOption, countryShapes, moduleKey } = useSatQuery();
  const listId = useId();
  const [drawing, setDrawing] = useState(false);
  const [size, setSize] = useState(defaultSize ?? sizes[0].metres);
  const [coords, setCoords] = useState("");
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

  // Remember this page's box (Farm health and Flood check each keep their own).
  const restored = useRef(false);
  useEffect(() => {
    if (restored.current) return;
    restored.current = true;
    if (box) return;
    try {
      const saved = JSON.parse(window.localStorage.getItem(BOX_STORAGE_PREFIX + moduleKey) ?? "null") as unknown;
      if (Array.isArray(saved) && saved.length === 4 && saved.every((v) => typeof v === "number" && Number.isFinite(v)))
        setBox(saved as FieldBox);
    } catch {
      // nothing saved
    }
  }, [box, moduleKey, setBox]);
  useEffect(() => {
    if (!restored.current) return;
    try {
      if (box) window.localStorage.setItem(BOX_STORAGE_PREFIX + moduleKey, JSON.stringify(box));
      else window.localStorage.removeItem(BOX_STORAGE_PREFIX + moduleKey);
    } catch {
      // storage blocked: fine for this visit
    }
  }, [box, moduleKey]);

  const centre: [number, number] = [(bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2];
  const accept = (next: FieldBox) => {
    if (next[2] - next[0] > maxDegrees || next[3] - next[1] > maxDegrees) {
      setProblem(`That box is too big for a ${noun} check. Draw a smaller one.`);
      return;
    }
    const outside = boxOutsideCountry(next, shape, countryName);
    if (outside) {
      setProblem(outside);
      return;
    }
    setProblem("");
    setBox(next);
  };
  const chooseCountry = (text: string) => {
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
              placeholder={countries.length ? "Type a country, e.g. India" : "Loading countries…"}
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
              onChange={(event) => resolvePlace(event.target.value || countryOption?.label || "")}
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
      </div>
      {!countryCode && (
        <p className="box-step-hint">Step 1: choose the country for this {noun} check. The map then shows only that country.</p>
      )}
      {countryCode && !box && (
        <p className="box-step-hint">
          Zoom in and click your {noun} inside {countryName}. A box of the chosen size appears around the spot.
        </p>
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
        view={regionView}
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
        onOutside={() => setProblem(`That spot is outside ${countryName || "the chosen country"}. Click inside the country, or change the country above.`)}
      />
      <div className="box-picker-row">
        <label className="box-size">
          <span>Box size</span>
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
          <PencilLine size={18} /> {drawing ? "Tap two opposite corners…" : `Draw my own ${noun} corners`}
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
      </div>
      <p className="module-note">
        {box ? (
          <>
            <b>Chosen {noun}:</b> {boxSizeText(box)} · {box.map((v) => v.toFixed(4)).join(", ")}. Click elsewhere to move it, or change the box size.
          </>
        ) : (
          `Click a spot on the map, or press “Draw” and tap two opposite corners.`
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
