// The analysis area is always a square on the ground: its side is exactly the chosen size in km
// (10 km → 10 × 10 km), and it always stays inside the place the person chose (country, state or
// city). Naman, 16 Dec: "it often shows as a round circle", "it must never go outside my city".
// No imports except country-shape on purpose: the tests run this file directly with Node.
import { COAST_TOLERANCE, boxInFrame, nearCountry, nearestOutlinePoint, pointInCountry, withinReach, wrapLon, type CountryGeometry } from "./country-shape.ts";

export type SquareBox = [number, number, number, number];

const M_PER_DEG_LAT = 110_574;
const M_PER_DEG_LON = 111_320;
const r5 = (value: number) => Number(value.toFixed(5));
const cosLat = (lat: number) => Math.max(0.1, Math.cos((lat * Math.PI) / 180));

/** Square of `metres` side on the ground, centred on lon/lat (west, south, east, north). */
export function squareAround(lon: number, lat: number, metres: number): SquareBox {
  const dLat = metres / 2 / M_PER_DEG_LAT;
  const dLon = metres / 2 / (M_PER_DEG_LON * cosLat(lat));
  return [r5(lon - dLon), r5(lat - dLat), r5(lon + dLon), r5(lat + dLat)];
}

/** [east-west, north-south] side of a box on the ground, in km. */
export function squareSidesKm(box: readonly number[]): [number, number] {
  const lat = (box[1] + box[3]) / 2;
  return [((box[2] - box[0]) * M_PER_DEG_LON * cosLat(lat)) / 1000, ((box[3] - box[1]) * M_PER_DEG_LAT) / 1000];
}

/** "10 km" or "500 m": the chosen square side in plain words. */
export function sideText(metres: number): string {
  return metres >= 1000 ? `${Number((metres / 1000).toFixed(1))} km` : `${Math.round(metres)} m`;
}

/** The place the square must stay inside: its outline (country or state) and/or its box (state or city). */
export type SquareRegion = {
  name: string;
  /** West, south, east, north limit (a state's or city's extent). */
  box?: readonly number[] | null;
  /** Outline the whole square must stay inside (country or state). */
  shape?: CountryGeometry | null;
  /** Every other country: with this list the square's edge may lie over the sea, never over a neighbour. */
  others?: readonly CountryGeometry[];
  /** Ships and oil questions: the square may be placed on the sea near the country. */
  sea?: boolean;
};

/** How far from the country a sea square may be, in degrees of latitude (about 220 km). */
export const SEA_REACH = 2;

const extents = new WeakMap<object, [number, number, number, number][]>();
function onLandOf(lon: number, lat: number, geometry: CountryGeometry): boolean {
  let boxes = extents.get(geometry);
  if (!boxes) {
    const parts = geometry.type === "Polygon" ? [geometry.coordinates] : geometry.coordinates;
    boxes = parts.map(([outer = []]) => {
      const box: [number, number, number, number] = [Infinity, Infinity, -Infinity, -Infinity];
      for (const [x, y] of outer) {
        box[0] = Math.min(box[0], x); box[1] = Math.min(box[1], y); box[2] = Math.max(box[2], x); box[3] = Math.max(box[3], y);
      }
      return box;
    });
    extents.set(geometry, boxes);
  }
  const x = wrapLon(lon);
  return boxes.some((b) => x >= b[0] && x <= b[2] && lat >= b[1] && lat <= b[3]) && pointInCountry(x, lat, geometry);
}
const inOthers = (lon: number, lat: number, region: SquareRegion) => (region.others ?? []).some((g) => onLandOf(lon, lat, g));

const inBox = (lon: number, lat: number, box: readonly number[]) =>
  lon >= box[0] && lon <= box[2] && lat >= box[1] && lat <= box[3];

/** Points around the square's edge (corners and three points on each side) and its centre. */
function edgePoints(box: SquareBox): [number, number][] {
  const [w, s, e, n] = box;
  const points: [number, number][] = [[(w + e) / 2, (s + n) / 2]];
  for (const t of [0, 0.25, 0.5, 0.75]) {
    points.push([w + (e - w) * t, s], [e, s + (n - s) * t], [e - (e - w) * t, n], [w, n - (n - s) * t]);
  }
  return points;
}

/** True when the whole square lies inside the region (outline with the usual coast margin, and box). */
export function squareInside(box: SquareBox, region: SquareRegion): boolean {
  const [w, s, e, n] = box;
  if (region.box) {
    const limit = boxInFrame(region.box, box);
    if (w < limit[0] - 1e-9 || s < limit[1] - 1e-9 || e > limit[2] + 1e-9 || n > limit[3] + 1e-9) return false;
  }
  if (!region.shape) return true;
  const shape = region.shape;
  // The centre must be really inside (never in the neighbour country); the edge may touch the
  // simplified coast line by the usual ~7 km margin.
  const cLon = (w + e) / 2, cLat = (s + n) / 2;
  if (region.sea) {
    if (!withinReach(cLon, cLat, shape, SEA_REACH) || inOthers(cLon, cLat, region)) return false;
  } else if (!pointInCountry(cLon, cLat, shape)) return false;
  // With the other countries known, the edge may also lie over the sea (small islands, coastal cities).
  return edgePoints(box).every(
    ([lon, lat]) => nearCountry(lon, lat, shape, COAST_TOLERANCE) || (region.others !== undefined && !inOthers(lon, lat, region)),
  );
}

/** Move a square so it sits inside a box (it keeps its size). */
function clampInto(box: SquareBox, limit: readonly number[]): SquareBox {
  let [w, s, e, n] = box;
  const dx = w < limit[0] ? limit[0] - w : e > limit[2] ? limit[2] - e : 0;
  const dy = s < limit[1] ? limit[1] - s : n > limit[3] ? limit[3] - n : 0;
  w += dx; e += dx; s += dy; n += dy;
  return [r5(w), r5(s), r5(e), r5(n)];
}

/**
 * The square of `metres` side for a click at lon/lat, kept inside the chosen place.
 * A click outside the place is refused; a square that crosses the border is slid inwards (the
 * smallest move that fits); a square bigger than the place is refused with a plain message.
 */
export function fitSquare(longitude: number, lat: number, metres: number, chosen: SquareRegion): { box: SquareBox } | { problem: string } {
  const lon = wrapLon(longitude);
  const name = chosen.name || "the place you chose";
  // A state such as Alaska has a box that runs past 180°: bring it next to the click first.
  const region: SquareRegion = chosen.box ? { ...chosen, box: boxInFrame(chosen.box, [lon, lat, lon, lat]) } : chosen;
  const outside = region.box ? !inBox(lon, lat, region.box) : false;
  if (region.sea && region.shape && !outside && !withinReach(lon, lat, region.shape, SEA_REACH)) {
    return { problem: `That spot is too far out at sea. Click the sea within about 200 km of ${name}.` };
  }
  if (outside || (region.shape && !region.sea && !nearCountry(lon, lat, region.shape))) {
    return { problem: `That spot is outside ${name}. Click inside ${name}, or choose another place.` };
  }
  const side = sideText(metres);
  if (region.box) {
    const [limitW, limitH] = squareSidesKm(region.box);
    if (metres / 1000 > limitW + 1e-6 || metres / 1000 > limitH + 1e-6) {
      return { problem: `A ${side} square is bigger than ${name}. Choose a smaller size.` };
    }
  }
  // A square centred at a spot, moved inside the place's box; recentred once so the east-west side
  // stays exact at the new latitude.
  // A square never crosses the 180° line (the satellite services take -180 to 180): it stops at it.
  const offLine = (sq: SquareBox): SquareBox => (sq[0] >= -180 && sq[2] <= 180 ? sq : clampInto(sq, [-180, -90, 180, 90]));
  const placeAt = (cLon: number, cLat: number): SquareBox => {
    let sq = offLine(squareAround(wrapLon(cLon), cLat, metres));
    if (!region.box) return sq;
    sq = clampInto(sq, region.box);
    sq = squareAround((sq[0] + sq[2]) / 2, (sq[1] + sq[3]) / 2, metres);
    return clampInto(sq, region.box);
  };
  const square = placeAt(lon, lat);
  if (squareInside(square, region)) return { box: square };
  // Slide inwards: try moves of a quarter side, nearest first, up to one full side.
  const width = square[2] - square[0];
  const height = square[3] - square[1];
  const moves: [number, number][] = [];
  for (let i = -4; i <= 4; i++) for (let j = -4; j <= 4; j++) if (i || j) moves.push([i, j]);
  moves.sort((a, b) => a[0] ** 2 + a[1] ** 2 - (b[0] ** 2 + b[1] ** 2));
  for (const [i, j] of moves) {
    const dx = (i * width) / 4;
    const dy = (j * height) / 4;
    const moved = placeAt((square[0] + square[2]) / 2 + dx, (square[1] + square[3]) / 2 + dy);
    if (squareInside(moved, region)) return { box: moved };
  }
  // A strip of land narrower than those moves (an atoll): centre the square on its nearest shore.
  const shore = region.shape && !region.sea ? nearestOutlinePoint(lon, lat, region.shape) : null;
  if (shore && shore.distance <= COAST_TOLERANCE * 1.5) {
    const step = 0.0004;
    for (const [i, j] of [[0, 0], [1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]]) {
      const onShore = placeAt(shore.lon + i * step, shore.lat + j * step);
      if (squareInside(onShore, region)) return { box: onShore };
    }
  }
  return { problem: `A ${side} square does not fit inside ${name} at that spot. Click further inside ${name}, or choose a smaller size.` };
}

/** Every country outline except the chosen one. */
export function otherCountries(shapes: Record<string, CountryGeometry>, own: CountryGeometry | null): CountryGeometry[] {
  return Object.values(shapes).filter((shape) => shape !== own);
}

/** A picked place as the pickers know it (a country, state or city from the place lists). */
export type PickedPlace = {
  label: string;
  kind: "country" | "state" | "city";
  countryName: string;
  viewBounds: readonly number[];
};
type StateFeature = { properties: { name?: string; admin?: string } | null; geometry: { type: string; coordinates: unknown } | null };

/** "Gujarat, India — state/province" → "Gujarat"; "Pune, India — city" → "Pune". */
export function placeName(place: PickedPlace): string {
  return place.label.replace(/ — (country|state\/province|city)$/, "").replace(/ \(-?\d+\.\d+, -?\d+\.\d+\)$/, "").replace(`, ${place.countryName}`, "");
}

/**
 * Where the square must stay: a city keeps it inside the city's own area (and on land of its country),
 * a state inside the state's outline, a country inside the country's outline.
 */
export function regionFor(
  place: PickedPlace | null,
  countryShape: CountryGeometry | null,
  countryName: string,
  states: readonly StateFeature[] = [],
  shapes?: Record<string, CountryGeometry>,
  sea = false,
): SquareRegion {
  const base = { sea, ...(shapes ? { others: otherCountries(shapes, countryShape) } : {}) };
  if (!place || place.kind === "country") return { ...base, name: countryName || place?.countryName || "", shape: countryShape };
  const name = placeName(place);
  if (place.kind === "state") {
    const feature = states.find((item) => item.properties?.name === name && item.properties?.admin === place.countryName);
    const geometry = feature?.geometry;
    const shape = geometry && (geometry.type === "Polygon" || geometry.type === "MultiPolygon") ? (geometry as CountryGeometry) : countryShape;
    // Next to a state, its own country is a neighbour too (the square stays in the state, or over the sea).
    return { ...base, ...(shapes && shape !== countryShape ? { others: Object.values(shapes) } : {}), name, box: place.viewBounds, shape };
  }
  return { ...base, name, box: place.viewBounds, shape: countryShape };
}
