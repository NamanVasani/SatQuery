import { geoContains } from "d3-geo";
import type { Feature, Geometry } from "geojson";

export type AreaState = Feature<Geometry, { name?: string; admin?: string }>;
export type AreaCity = { name: string; admin1: string; country: string; lat: number; lon: number };
type BBox = [number, number, number, number];

const EARTH_KM = 6371.0088;
const rad = (degrees: number) => (degrees * Math.PI) / 180;

function distanceKm(lat1: number, lon1: number, lat2: number, lon2: number) {
  const a =
    Math.sin(rad(lat2 - lat1) / 2) ** 2 +
    Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(rad(lon2 - lon1) / 2) ** 2;
  return 2 * EARTH_KM * Math.asin(Math.sqrt(a));
}

/** Plain-language description of the exact box the modules analyse. */
export function describeArea(bbox: BBox, cities: AreaCity[], states: AreaState[] = []) {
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
  if (!nearest) return { size, centre, near: "", summary: `${size} area centred at ${centre}` };
  // Prefer the state outline containing the centre; the city list's admin-1 field is dated.
  const state = states.find((feature) => geoContains(feature, [lon, lat]));
  const region = [state?.properties.name ?? nearest.admin1, state?.properties.admin ?? nearest.country].filter((part, index, all) => part && all.indexOf(part) === index).join(", ");
  const near = best < 5 ? `at ${nearest.name}, ${region}` : `${Math.round(best)} km from ${nearest.name}, ${region}`;
  return { size, centre, near, summary: `${size} area centred at ${centre} (${near})` };
}
