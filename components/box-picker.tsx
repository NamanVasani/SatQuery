"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Crosshair, Globe } from "lucide-react";
import CountryCombo from "@/components/country-combo";
import MapRow, { SelectedAreaSummary } from "@/components/map-row";
import { useSatQuery } from "@/components/satquery-provider";
import type { FieldBox } from "@/components/field-map";
import { matchPlaces } from "@/lib/geography";
import { WORLD_VIEW, countryMainParts } from "@/lib/country-shape";
import { savedRegion } from "@/lib/module-location";
import { API_URL, apiFetch } from "@/lib/api";
import { englishOnly } from "@/lib/local-names";
import { announceAreaPicked, boxTooBig } from "@/lib/area-guard";
import { fitSquare, otherCountries, regionFor, sideText, squareAround, squareInside, type SquareRegion } from "@/lib/square-area";

const FieldMap = dynamic(() => import("@/components/field-map"), {
  ssr: false,
  loading: () => <div className="leaflet-root field-map map-loading">Loading map…</div>,
});

/** Square box of `metres` side centred on lon/lat (the same square every picker draws). */
export function boxAround(lon: number, lat: number, metres: number): FieldBox {
  return squareAround(lon, lat, metres);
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
  readyOnly = false,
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
  /** Light server: this page has ready places only, so there is nothing to choose here (lib/ready.ts). */
  readyOnly?: boolean;
}) {
  const { place, setPlace, placeOptions, placesLoading, locationDataError, retryLocations, resolvePlace, selectedOption, countryShapes, areaStates, readySize } = useSatQuery();
  const [size, setSize] = useState(defaultSize ?? sizes[0].metres);
  const [problem, setProblem] = useState("");
  // A ready place was picked (light server only): the size list shows its size.
  const [shownSize, setShownSize] = useState(readySize);
  if (readySize && readySize !== shownSize) {
    setShownSize(readySize);
    setProblem("");
    if (sizes.some((item) => item.metres === readySize.metres)) setSize(readySize.metres);
  }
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
  const countryNames = useMemo(() => countries.map((option) => clean(option.label)), [countries]);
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
  // First view: the main country, not its far-away islands (same as Land & change and Night lights).
  const mainView = useMemo(
    () => ((shape && countryMainParts(shape)?.box) as FieldBox | null | undefined) ?? (countryOption?.viewBounds as FieldBox | undefined) ?? null,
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

  // Where the square must stay: the chosen state (list or server outline) or the whole country.
  const region: SquareRegion = useMemo(() => {
    if (selectedOption && selectedOption.kind !== "country") return regionFor(selectedOption, shape, countryName, areaStates as never, countryShapes);
    const others = otherCountries(countryShapes, shape);
    if (pickedRegion) return { name: pickedRegion.name, box: pickedRegion.bbox, shape, others };
    return { name: countryName, shape, others };
  }, [selectedOption, pickedRegion, shape, countryName, areaStates, countryShapes]);
  /** A square of `metres` side around lon/lat, kept inside the chosen place. */
  const placeSquare = (lon: number, lat: number, metres: number): boolean => {
    const fitted = fitSquare(lon, lat, metres, region);
    if ("problem" in fitted) {
      setProblem(fitted.problem);
      return false;
    }
    if (boxTooBig(fitted.box, maxDegrees)) {
      setProblem(`That square is too big for ${/^[aeiou]/i.test(noun) ? "an" : "a"} ${noun} check. Choose a smaller size.`);
      return false;
    }
    setProblem("");
    setBox(fitted.box);
    announceAreaPicked();
    return true;
  };
  /** A new state or region: a square outside it no longer counts. */
  const keepInside = (next: SquareRegion) => {
    if (box && !squareInside(box, next)) setBox(null);
  };
  const chooseCountry = (text: string) => {
    const typed = text.trim().toLocaleLowerCase();
    // "India" and "India (भारत)" both pick India.
    // "USA", "United States" and "UK" too (same everyday names as the main place search).
    const match =
      countries.find((option) => [clean(option.label), englishOnly(clean(option.label))].some((name) => name.toLocaleLowerCase() === typed)) ??
      matchPlaces(countries, text)[0];
    if (!match) {
      if (text.trim()) setProblem(placesLoading ? "The country list is still loading. Your country is chosen as soon as it arrives." : "Pick a country from the list.");
      return;
    }
    setProblem("");
    setCountryDraft(null);
    if (match.country !== countryCode) setBox(null);
    resolvePlace(match.label, true);
  };
  const sizeSelect = (
    <label className="box-size">
      <span>Square size</span>
      <select
        value={size}
        onChange={(event) => {
          const metres = Number(event.target.value);
          setSize(metres);
          // Resize the square already placed, around the same centre (still inside the place).
          if (box) placeSquare((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, metres);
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
  const countryBox = (extra = "") => (
    <div className={`box-country search-card${extra}`}>
      <span className="search-card-title">Country</span>
      <span className="box-country-input">
        <Globe size={22} aria-hidden="true" />
        <CountryCombo
          value={countryText}
          options={countryNames}
          onType={(text) => {
            setCountryDraft(text);
            setProblem("");
            if (countries.some((option) => clean(option.label) === text)) chooseCountry(text);
          }}
          onPick={(text) => chooseCountry(text)}
          placeholder={placesLoading ? "Loading countries…" : "Search a country"}
          loading={placesLoading}
          ariaLabel={`Country for this ${noun} check`}
          disabled={disabled}
        />
      </span>
    </div>
  );
  const readySide = (
    <div className="box-picker map-row-controls">
      {box ? <SelectedAreaSummary box={box} noun="area" smallBoxNote={false} where={place} /> : <p className="module-note">The map shows the ready place you pick above.</p>}
    </div>
  );
  const side = readyOnly ? readySide : (
    <div className="box-picker map-row-controls">
      {countryBox(" box-country-desktop")}
      {countryCode && extraRegions.length > 0 && (
        <label className="box-state">
          <span>State / province (optional)</span>
          <select
            value={pickedRegion?.name ?? ""}
            onChange={(event) => {
              const region = extraRegions.find((item) => item.name === event.target.value);
              setRegionPick(region ? { code: countryCode, ...region } : null);
              setProblem("");
              keepInside(region ? { name: region.name, box: region.bbox, shape, others: otherCountries(countryShapes, shape) } : { name: countryName, shape, others: otherCountries(countryShapes, shape) });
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
              const picked = states.find((option) => option.label === event.target.value) ?? null;
              setProblem("");
              keepInside(regionFor(picked, shape, countryName, areaStates as never, countryShapes));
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
      {region.box && (
        <button
          type="button"
          className="secondary-button"
          onClick={() => placeSquare((region.box![0] + region.box![2]) / 2, (region.box![1] + region.box![3]) / 2, size)}
          disabled={disabled}
        >
          <Crosshair size={18} /> Centre of {region.name}
        </button>
      )}
      <SelectedAreaSummary box={box} noun={noun} smallBoxNote={smallBoxNote} where={box ? (region.name === countryName ? countryName : `${region.name}, ${countryName}`) : ""} />
      {problem && (
        <p className="api-error" role="alert">
          {problem}
        </p>
      )}
      {locationDataError && !countries.length && (
        <div className="api-error" role="alert">
          The country list could not load. <button type="button" onClick={retryLocations}>Try again</button>
        </div>
      )}
    </div>
  );
  const map = (
    <div className="map-row-mapbox">
      {readyOnly ? (
        <p className="box-step-hint">{box ? `The square is ${place}.` : "Pick a ready place above to see it on the map."}</p>
      ) : (<>
      {!countryCode && (
        <p className="box-step-hint">Step 1: choose the country for this {noun} check. The map then shows only that country.</p>
      )}
      {countryCode && !box && (
        <p className="box-step-hint">
          Click your {noun} inside {region.name || countryName}. A {sideText(size)} × {sideText(size)} square appears around the spot.
        </p>
      )}
      {countryCode && box && (
        <p className="box-step-hint">Click elsewhere inside {region.name || countryName} to move the square, or change the square size.</p>
      )}
      </>)}
      <FieldMap
        key={countryCode || "world"}
        box={box}
        // Before a country is chosen: the whole Earth, not a zoomed-in sample farm.
        start={box ?? mainView ?? WORLD_VIEW}
        drawing={false}
        onBox={() => undefined}
        overlay={overlay}
        country={shape}
        countryBounds={mainView}
        view={(focusBox ? atLeast(widen(focusBox), 0.06) : null) ?? regionView ?? mainView}
        onPoint={
          disabled || readyOnly
            ? undefined
            : (lon, lat) => {
                if (!countryCode) {
                  setProblem(`Choose a country first, then click your ${noun} on the map.`);
                  return;
                }
                placeSquare(lon, lat, size);
              }
        }
        onOutside={() => !readyOnly && setProblem(`That spot is outside ${countryName || "the chosen country"}. Click inside ${countryName || "the country"}, or change the country.`)}
      />
      {mapExtra}
    </div>
  );
  return <MapRow side={side} map={map} label={`Choose your ${noun}`} />;
}
