import { geoContains } from "d3-geo";
import type { Feature, Geometry } from "geojson";

export type AreaState = Feature<Geometry, { name?: string; admin?: string }>;
import { withLocal } from "./local-names.ts";

export type AreaCity = { name: string; admin1: string; country: string; lat: number; lon: number; local?: string; population?: number };
type BBox = [number, number, number, number];

const EARTH_KM = 6371.0088;
const rad = (degrees: number) => (degrees * Math.PI) / 180;

function distanceKm(lat1: number, lon1: number, lat2: number, lon2: number) {
  const a =
    Math.sin(rad(lat2 - lat1) / 2) ** 2 +
    Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(rad(lon2 - lon1) / 2) ** 2;
  return 2 * EARTH_KM * Math.asin(Math.sqrt(a));
}

/** How far from a city's centre point still counts as "in" that city (bigger cities reach further). */
export function cityRadiusKm(population?: number) {
  if (!population || !Number.isFinite(population) || population <= 0) return 5;
  return Math.min(25, Math.max(5, 2.5 * Math.sqrt(population / 100_000)));
}

/** True for a picked place name; false for empty, "Area at 21.2, 72.8", typed coordinates or drawn boxes. */
export function isNamedPlace(place?: string) {
  const text = (place ?? "").trim();
  return Boolean(text) && !/^(area\b|custom\b|-?\d)/i.test(text);
}

/** One side of a box in plain words: metres below 1 km, one decimal below 100 km. */
export function formatKm(km: number) {
  if (km < 1) return `${Math.max(10, Math.round((km * 1000) / 10) * 10)} m`;
  if (km < 100) return `${(Math.round(km * 10) / 10).toString()} km`;
  return `${Math.round(km)} km`;
}

/** "about 49.6 × 55.3 km", "about 330 × 330 m": the real width × height, never "0 × 0 km". */
export function sizeText(widthKm: number, heightKm: number) {
  const w = formatKm(widthKm),
    h = formatKm(heightKm);
  const wUnit = w.split(" ")[1],
    hUnit = h.split(" ")[1];
  return wUnit === hUnit ? `about ${w.split(" ")[0]} × ${h}` : `about ${w} × ${h}`;
}

/** Width × height of a square box `sizeDeg` degrees across, centred at latitude `lat`. */
export function degreeBoxSize(sizeDeg: number, lat: number) {
  return sizeText(...boxSideKm([0, lat - sizeDeg / 2, sizeDeg, lat + sizeDeg / 2]));
}

/** Width and height in km, with the same numbers as the "Selected area" box on every page. */
export function boxSideKm([west, south, east, north]: BBox): [number, number] {
  const lat = (south + north) / 2;
  return [(east - west) * 111.32 * Math.cos((lat * Math.PI) / 180), (north - south) * 110.574];
}

/**
 * Plain-language description of the exact box the modules analyse.
 * `label` is a title for the place (never coordinates): "Ahmedabad (અમદાવાદ), Gujarat, India" when the box is inside a
 * built-in city, else the picked place name, else "Area 12 km from Surat (સુરત), Gujarat, India".
 */
export function describeArea(bbox: BBox, cities: AreaCity[], states: AreaState[] = [], place = "") {
  const [west, south, east, north] = bbox;
  const lat = (south + north) / 2,
    lon = (west + east) / 2;
  const [widthKm, heightKm] = boxSideKm(bbox);
  let nearest: AreaCity | null = null,
    best = Infinity;
  for (const city of cities) {
    const d = distanceKm(lat, lon, city.lat, city.lon);
    if (d < best) {
      best = d;
      nearest = city;
    }
  }
  const size = sizeText(widthKm, heightKm);
  const named = isNamedPlace(place) ? place.trim() : "";
  if (!nearest) {
    const near = named ? `in ${named}` : "";
    return { size, near, label: named || "Selected area", summary: near ? `${size} area ${near}` : `${size} area` };
  }
  // Prefer the state outline containing the centre; the city list's admin-1 field is dated.
  const state = states.find((feature) => geoContains(feature, [lon, lat]));
  const region = [state?.properties.name ?? nearest.admin1, state?.properties.admin ?? nearest.country].filter((part, index, all) => part && all.indexOf(part) === index).join(", ");
  const city = withLocal(nearest.name, nearest.local);
  const country = state?.properties.admin ?? nearest.country;
  // "Germany" alone says little: a country name gives way to "Area 12 km from Leipzig, Saxony, Germany".
  const specific = named === country ? "" : named;
  const inside = best <= cityRadiusKm(nearest.population);
  const nameOfPlace = `${city}${region ? `, ${region}` : ""}`;
  const fromCity = `${Math.round(best)} km from ${nameOfPlace}`;
  const near = inside ? `in ${nameOfPlace}` : specific ? `in ${specific}` : fromCity;
  const label = inside ? nameOfPlace : specific || `Area ${fromCity}`;
  return { size, near, label, summary: `${size} area ${near}` };
}
