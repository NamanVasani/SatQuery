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
