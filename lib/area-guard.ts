/** Shows the top "select an area first" pop-up and scrolls to the map. */
export const AREA_PROMPT_EVENT = "satquery:need-area";

/** Fired when a square was placed: the "select an area first" pop-up closes at once. */
export const AREA_PICKED_EVENT = "satquery:area-picked";

export function announceAreaPicked() {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent(AREA_PICKED_EVENT));
}

export function askForArea(message?: string) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent(AREA_PROMPT_EVENT, { detail: message ?? "" }));
  const map = document.querySelector(".map-row-map, .leaflet-container");
  map?.scrollIntoView({ behavior: "smooth", block: "center" });
}

type Box = readonly number[];
const sameBox = (a: Box, b: Box | null | undefined) => Boolean(b && a.length === 4 && a.every((value, index) => value === b[index]));

/**
 * True when the page has a real area to analyse. A country on its own is not an area (its sample box
 * is only a placeholder), but a box chosen afterwards (map click, typed corners, drawn box) is,
 * even while the country stays selected (bug: after choosing a country, a map click still showed
 * "Select from the map").
 */
export function isAreaReady(location: {
  hasSelectedLocation: boolean;
  selectedKind: string | null;
  bbox: Box;
  optionBbox?: Box | null;
}): boolean {
  if (!location.hasSelectedLocation) return false;
  if (location.selectedKind !== "country") return true;
  return !sameBox(location.bbox, location.optionBbox);
}

/**
 * Box size check on the ground: a degree of longitude shrinks with latitude, so the east-west side is
 * scaled by cos(latitude) before it is compared (bug: "30 km" or "50 km" boxes were refused away from
 * the equator because they are more than the limit in raw degrees there). Same rule as the server.
 */
export function boxTooBig(box: Box, maxDegrees: number): boolean {
  const [west, south, east, north] = box;
  const lat = ((south + north) / 2) * (Math.PI / 180);
  const width = (east - west) * Math.max(Math.cos(lat), 0.01);
  return width > maxDegrees + 1e-6 || north - south > maxDegrees + 1e-6;
}
