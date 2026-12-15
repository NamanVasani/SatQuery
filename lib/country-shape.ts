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
export function pointInCountry(lon: number, lat: number, geometry: CountryGeometry): boolean {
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
  return [[t, 0], [-t, 0], [0, t], [0, -t], [t, t], [t, -t], [-t, t], [-t, -t]].some(([dx, dy]) =>
    pointInCountry(lon + dx, lat + dy, geometry),
  );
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

/**
 * The country's main picture: parts across the 180° line moved next to the main land (so Russia, Fiji
 * and the USA are never split; longitudes may run past 180), far-away parts left out.
 * Returns the parts as a MultiPolygon, their box and how many parts were left out.
 */
export function countryMainParts(geometry: CountryGeometry): { geometry: CountryGeometry; box: Box4; leftOut: number } | null {
  const valid = polygons(geometry).filter((poly) => poly[0] && poly[0].length >= 3);
  if (!valid.length) return null;
  let boxes = valid.map(ringsBox);
  const main = boxes.reduce((best, box, i) => (boxArea(box) > boxArea(boxes[best]) ? i : best), 0);
  const centre = (boxes[main][0] + boxes[main][2]) / 2;
  const shifted = valid.map((poly, i) => {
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
  boxes = shifted.map(ringsBox);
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
  const keptBoxes = kept.map((i) => boxes[i]);
  return {
    geometry: { type: "MultiPolygon", coordinates: kept.map((i) => shifted[i]) },
    box: [
      Math.min(...keptBoxes.map((b) => b[0])),
      Math.min(...keptBoxes.map((b) => b[1])),
      Math.max(...keptBoxes.map((b) => b[2])),
      Math.max(...keptBoxes.map((b) => b[3])),
    ],
    leftOut: valid.length - kept.length,
  };
}
