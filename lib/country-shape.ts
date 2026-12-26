// Country outlines for the module maps: "is this click inside the country?" and the grey mask
// that hides everything outside it. Coordinates are GeoJSON [longitude, latitude].
// No imports on purpose: the tests run this file directly with Node.

export type Ring = number[][];
export type CountryGeometry =
  | { type: "Polygon"; coordinates: Ring[] }
  | { type: "MultiPolygon"; coordinates: Ring[][] };

function polygons(geometry: CountryGeometry): Ring[][] {
  return geometry.type === "Polygon" ? [geometry.coordinates] : geometry.coordinates;
}

/** Any longitude as -180…180 (a map can run past the 180° line, the outlines never do). */
export const wrapLon = (lon: number): number => (lon >= -180 && lon <= 180 ? lon : ((((lon + 180) % 360) + 360) % 360) - 180);

function insideRing(lon: number, lat: number, ring: Ring): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if (yi > lat !== yj > lat && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** True when the point is inside the country (outer ring, not in a hole such as a lake or enclave). */
export function pointInCountry(longitude: number, lat: number, geometry: CountryGeometry): boolean {
  const lon = wrapLon(longitude);
  return polygons(geometry).some(
    ([outer, ...holes]) => outer && insideRing(lon, lat, outer) && !holes.some((hole) => insideRing(lon, lat, hole)),
  );
}

/**
 * The country outlines are simplified (about 1:50 million), so real coastal places such as Kochi,
 * Goa, Visakhapatnam or the Fort area of Mumbai fall a few km "into the sea". A spot counts as in the
 * country when it, or a point up to COAST_TOLERANCE degrees (about 7 km) around it, is inside.
 */
export const COAST_TOLERANCE = 0.06;
export function nearCountry(lon: number, lat: number, geometry: CountryGeometry, tolerance = COAST_TOLERANCE): boolean {
  if (pointInCountry(lon, lat, geometry)) return true;
  const t = tolerance;
  if ([[t, 0], [-t, 0], [0, t], [0, -t], [t, t], [t, -t], [-t, t], [-t, -t]].some(([dx, dy]) =>
    pointInCountry(lon + dx, lat + dy, geometry),
  )) return true;
  // Atolls are thinner than those steps (Funafuti, Tarawa): measure to the shore itself.
  return (nearestOutlinePoint(lon, lat, geometry)?.distance ?? Infinity) <= t;
}

/** True within `degrees` (north-south scale) of the country: used for ships and oil questions at sea. */
export function withinReach(longitude: number, lat: number, geometry: CountryGeometry, degrees: number): boolean {
  if (nearCountry(longitude, lat, geometry)) return true;
  return (nearestOutlinePoint(longitude, lat, geometry)?.distance ?? Infinity) <= degrees;
}

/** The outline point closest to a spot and how far it is, in degrees of latitude. */
export function nearestOutlinePoint(longitude: number, lat: number, geometry: CountryGeometry): { lon: number; lat: number; distance: number } | null {
  const lon = wrapLon(longitude);
  const scale = Math.max(0.1, Math.cos((lat * Math.PI) / 180));
  let best: { lon: number; lat: number; distance: number } | null = null;
  for (const [outer] of polygons(geometry))
    for (const [x, y] of outer ?? []) {
      const across = Math.abs(x - lon);
      const distance = Math.hypot(Math.min(across, 360 - across) * scale, y - lat);
      if (!best || distance < best.distance) best = { lon: x, lat: y, distance };
    }
  return best;
}

/**
 * The same country check as a map click, for typed "lat, lon" centres and drawn or typed corner boxes:
 * "" when the box centre is inside the country (or no country is chosen yet), else a plain message.
 */
export function boxOutsideCountry(
  box: [number, number, number, number],
  geometry: CountryGeometry | null | undefined,
  countryName = "",
): string {
  if (!geometry) return "";
  const lon = (box[0] + box[2]) / 2,
    lat = (box[1] + box[3]) / 2;
  if (nearCountry(lon, lat, geometry)) return "";
  return `That spot (${lat.toFixed(4)}, ${lon.toFixed(4)}) is outside ${countryName || "the chosen country"}. Type or click a place inside the country, or change the country above.`;
}

/** Leaflet [lat, lng] rings: the whole world with the country cut out (a grey mask outside the border). */
export function maskRings(geometry: CountryGeometry): [number, number][][] {
  const world: [number, number][] = [
    [-89.9, -360],
    [89.9, -360],
    [89.9, 360],
    [-89.9, 360],
  ];
  const holes = polygons(geometry).map(([outer]) => outer.map(([lon, lat]) => [lat, lon] as [number, number]));
  return [world, ...holes];
}

/** Leaflet [lat, lng] outlines of the country border. */
export function borderRings(geometry: CountryGeometry): [number, number][][] {
  return polygons(geometry).map(([outer]) => outer.map(([lon, lat]) => [lat, lon] as [number, number]));
}

/** West, south, east, north of a view that fits the whole Earth (used before a country is chosen). */
export const WORLD_VIEW: [number, number, number, number] = [-170, -58, 170, 78];

/** ISO3 code of the country that contains the point, or "" (used after typing "lat, lon"). */
export function findCountry(lon: number, lat: number, shapes: Record<string, CountryGeometry>): string {
  for (const [code, geometry] of Object.entries(shapes)) if (pointInCountry(lon, lat, geometry)) return code;
  return "";
}

// Same rule as the night-lights server (backend/app/nightlights.py main_parts): parts whose boxes are
// at most 6 degrees apart belong together (island chains such as Indonesia or Japan), and a part at
// least 15% the size of the biggest is always kept (Alaska). Far-away overseas parts (Hawaii, the
// Caribbean Netherlands, French Guiana) are left out, so the country itself fills the picture.
const PART_GAP_DEGREES = 6;
const PART_KEEP_SHARE = 0.15;
type Box4 = [number, number, number, number];

function ringsBox(rings: Ring[]): Box4 {
  const outer = rings[0];
  let w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
  for (const [x, y] of outer) {
    w = Math.min(w, x); e = Math.max(e, x); s = Math.min(s, y); n = Math.max(n, y);
  }
  return [w, s, e, n];
}
const boxArea = (b: Box4) => (b[2] - b[0]) * (b[3] - b[1]) * Math.cos((((b[1] + b[3]) / 2) * Math.PI) / 180);
const boxGap = (a: Box4, b: Box4) =>
  Math.max(Math.max(a[0], b[0]) - Math.min(a[2], b[2]), Math.max(a[1], b[1]) - Math.min(a[3], b[3]), 0);

/** Every part of the country next to its main land: parts across the 180° line are moved by 360°. */
function unwrapParts(geometry: CountryGeometry): { parts: Ring[][]; boxes: Box4[]; main: number } | null {
  const valid = polygons(geometry).filter((poly) => poly[0] && poly[0].length >= 3);
  if (!valid.length) return null;
  const boxes = valid.map(ringsBox);
  const main = boxes.reduce((best, box, i) => (boxArea(box) > boxArea(boxes[best]) ? i : best), 0);
  const centre = (boxes[main][0] + boxes[main][2]) / 2;
  const parts = valid.map((poly, i) => {
    const box = boxes[i];
    const crosses = box[2] - box[0] > 180;
    const shift = crosses ? 0 : 360 * Math.round((centre - (box[0] + box[2]) / 2) / 360);
    return poly.map((ring) =>
      ring.map(([x, y, ...rest]) => {
        const nx = crosses ? (x < centre - 180 ? x + 360 : x > centre + 180 ? x - 360 : x) : x + shift;
        return [nx, y, ...rest];
      }),
    );
  });
  return { parts, boxes: parts.map(ringsBox), main };
}

const joinBoxes = (boxes: Box4[]): Box4 => [
  Math.min(...boxes.map((b) => b[0])),
  Math.min(...boxes.map((b) => b[1])),
  Math.max(...boxes.map((b) => b[2])),
  Math.max(...boxes.map((b) => b[3])),
];

/**
 * The one longitude system of a country map: the whole outline in one piece and its box, both of which
 * may run past 180° (USA: about -188 to -67). Limits, outline, squares and views all use it; before,
 * the limits ran from 172 to 293 while the outline sat at -180 to 180, so the USA map was empty.
 */
export function countryFrame(geometry: CountryGeometry): { geometry: CountryGeometry; box: Box4 } | null {
  const all = unwrapParts(geometry);
  return all && { geometry: { type: "MultiPolygon", coordinates: all.parts }, box: joinBoxes(all.boxes) };
}

/** A box moved by whole turns (360°) so it sits next to `frame` on the map. */
export function boxInFrame<T extends readonly number[]>(box: T, frame: readonly number[] | null | undefined): Box4 {
  const turn = frame ? 360 * Math.round(((frame[0] + frame[2]) / 2 - (box[0] + box[2]) / 2) / 360) : 0;
  return [box[0] + turn, box[1], box[2] + turn, box[3]];
}

/**
 * The country's main picture: parts across the 180° line moved next to the main land (so Russia, Fiji
 * and the USA are never split; longitudes may run past 180), far-away parts left out.
 * Returns the parts as a MultiPolygon, their box and how many parts were left out.
 */
export function countryMainParts(geometry: CountryGeometry): { geometry: CountryGeometry; box: Box4; leftOut: number } | null {
  const all = unwrapParts(geometry);
  if (!all) return null;
  const { parts, boxes, main } = all;
  const big = boxArea(boxes[main]);
  const keep = new Set<number>([main]);
  boxes.forEach((box, i) => {
    if (boxArea(box) >= PART_KEEP_SHARE * big) keep.add(i);
  });
  for (let grown = true; grown; ) {
    grown = false;
    boxes.forEach((box, i) => {
      if (!keep.has(i) && [...keep].some((k) => boxGap(box, boxes[k]) <= PART_GAP_DEGREES)) {
        keep.add(i);
        grown = true;
      }
    });
  }
  const kept = [...keep].sort((a, b) => a - b);
  return {
    geometry: { type: "MultiPolygon", coordinates: kept.map((i) => parts[i]) },
    box: joinBoxes(kept.map((i) => boxes[i])),
    leftOut: parts.length - kept.length,
  };
}
