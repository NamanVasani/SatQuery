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

/**
 * Plain-language description of the exact box the modules analyse.
 * `label` is a title for the place: "Ahmedabad (અમદાવાદ), Gujarat, India" when the box is inside a
 * built-in city, else the picked place name, else "Area 12 km from Surat (સુરત), Gujarat, India".
 */
export function describeArea(bbox: BBox, cities: AreaCity[], states: AreaState[] = [], place = "") {
  const [west, south, east, north] = bbox;
  const lat = (south + north) / 2,
    lon = (west + east) / 2;
  const widthKm = distanceKm(lat, west, lat, east);
  const heightKm = distanceKm(south, lon, north, lon);
  let nearest: AreaCity | null = null,
    best = Infinity;
  for (const city of cities) {
    const d = distanceKm(lat, lon, city.lat, city.lon);
    if (d < best) {
      best = d;
      nearest = city;
    }
  }
  const size = `about ${Math.round(widthKm)} × ${Math.round(heightKm)} km`;
  const centre = `${Math.abs(lat).toFixed(2)}°${lat >= 0 ? "N" : "S"}, ${Math.abs(lon).toFixed(2)}°${lon >= 0 ? "E" : "W"}`;
  const named = isNamedPlace(place) ? place.trim() : "";
  if (!nearest) {
    const near = named ? `in ${named}` : "";
    return { size, centre, near, label: named || `Area at ${centre}`, summary: named ? `${size} area centred at ${centre} (${near})` : `${size} area centred at ${centre}` };
  }
  // Prefer the state outline containing the centre; the city list's admin-1 field is dated.
  const state = states.find((feature) => geoContains(feature, [lon, lat]));
  const region = [state?.properties.name ?? nearest.admin1, state?.properties.admin ?? nearest.country].filter((part, index, all) => part && all.indexOf(part) === index).join(", ");
  const city = withLocal(nearest.name, nearest.local);
  const inside = best <= cityRadiusKm(nearest.population);
  const nameOfPlace = `${city}${region ? `, ${region}` : ""}`;
  const fromCity = `${Math.round(best)} km from ${nameOfPlace}`;
  const near = inside ? `in ${nameOfPlace}` : named ? `in ${named}` : fromCity;
  const label = inside ? nameOfPlace : named || `Area ${fromCity}`;
  return { size, centre, near, label, summary: `${size} area centred at ${centre} (${near})` };
}
