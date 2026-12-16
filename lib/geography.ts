import { englishOnly } from "./local-names.ts";

export type BBox = [number, number, number, number];

export const wrapLongitude = (longitude: number) =>
  ((((longitude + 180) % 360) + 360) % 360) - 180;

export function geometryBBox(coordinates: unknown): BBox | null {
  const longitudes: number[] = [];
  let south = 90,
    north = -90;
  const visit = (value: unknown) => {
    if (!Array.isArray(value)) return;
    if (typeof value[0] === 'number' && typeof value[1] === 'number') {
      if (!Number.isFinite(value[0]) || !Number.isFinite(value[1]) || Math.abs(value[1]) > 90) return;
      longitudes.push(wrapLongitude(value[0]));
      south = Math.min(south, value[1]);
      north = Math.max(north, value[1]);
    } else value.forEach(visit);
  };
  visit(coordinates);
  if (!longitudes.length) return null;
  longitudes.sort((a, b) => a - b);
  let gap = -1,
    start = 0;
  for (let i = 0; i < longitudes.length; i++) {
    const next = (i + 1) % longitudes.length;
    const distance = longitudes[next] + (next === 0 ? 360 : 0) - longitudes[i];
    if (distance > gap) {
      gap = distance;
      start = next;
    }
  }
  const west = longitudes[start];
  return [west, south, west + 360 - gap, north];
}

export function visibleBBoxes([west, south, east, north]: BBox): BBox[] {
  if (![west, south, east, north].every(Number.isFinite)) return [];
  const width = east - west;
  south = Math.max(-85, south);
  north = Math.min(85, north);
  if (width <= 0 || width > 0.04 + 1e-10 || north <= south || north - south > 0.04 + 1e-10)
    return [];
  west = wrapLongitude(west);
  east = west + width;
  return east <= 180
    ? [[west, south, east, north]]
    : [
        [west, south, 180, north],
        [-180, south, east - 360, north],
      ];
}

/** Search key for a place name: lower case, accents removed ("Reykjavík" and "reykjavik" match). */
export function placeKey(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").replace(/ø/gi, "o").replace(/æ/gi, "ae").replace(/ð/gi, "d").replace(/ł/gi, "l").trim().toLocaleLowerCase();
}

/** Built-in places whose label matches the typed text, ignoring case and accents ("reykjavik, iceland"). */
/** Everyday short names people type for countries whose map name is longer or different. */
const COUNTRY_ALIASES: Record<string, string> = {
  usa: "united states of america",
  us: "united states of america",
  "united states": "united states of america",
  america: "united states of america",
  uk: "united kingdom",
  britain: "united kingdom",
  "great britain": "united kingdom",
  uae: "united arab emirates",
  "czech republic": "czechia",
  "ivory coast": "cote d'ivoire",
  drc: "dem. rep. congo",
  "democratic republic of the congo": "dem. rep. congo",
  "republic of korea": "south korea",
  korea: "south korea",
};

export function matchPlaces<T extends { label: string }>(options: T[], typed: string, keep: (option: T) => boolean = () => true): T[] {
  const exact = matchPlacesExactly(options, typed, keep);
  if (exact.length) return exact;
  const alias = COUNTRY_ALIASES[placeKey(typed)];
  if (alias) {
    const found = matchPlacesExactly(options, alias, keep);
    if (found.length) return found;
  }
  // "United States" or "Bangla": a start of exactly one country name.
  const key = placeKey(typed);
  if (key.length < 4) return [];
  const starts = options.filter(
    (option) =>
      keep(option) &&
      option.label.endsWith(" — country") &&
      placeKey(englishOnly(option.label)).replace(/ — country$/, "").startsWith(key),
  );
  return starts.length === 1 ? starts : [];
}

function matchPlacesExactly<T extends { label: string }>(options: T[], typed: string, keep: (option: T) => boolean): T[] {
  const key = placeKey(typed);
  return options.filter((option) => {
    if (!keep(option)) return false;
    const full = placeKey(option.label);
    const english = placeKey(englishOnly(option.label));
    const bare = (text: string) => text.replace(/ — (country|state\/province|city)$/, "");
    // "Ahmedabad, India" also finds "Ahmedabad (અમદાવાદ), India — city".
    return full === key || bare(full) === key || english === key || bare(english) === key;
  });
}

/** Box of the main land of a country: its largest polygon plus nearby islands (within ~10 degrees).
 * Far-away overseas parts (French Guiana and Réunion for France, Alaska and Hawaii for the USA) are left
 * out, so the first view shows the country itself instead of half the world. */
export function mainlandBBox(geometry: { type?: string; coordinates: unknown }): BBox | null {
  const polygons = (geometry.type === "MultiPolygon" ? geometry.coordinates : [geometry.coordinates]) as unknown[];
  const boxes = polygons.map((polygon) => geometryBBox(polygon)).filter((box): box is BBox => box !== null && box[0] <= box[2]);
  if (boxes.length === 0) return geometryBBox(geometry.coordinates);
  const area = (b: BBox) => (b[2] - b[0]) * (b[3] - b[1]) * Math.cos((((b[1] + b[3]) / 2) * Math.PI) / 180);
  const main = boxes.reduce((best, box) => (area(box) > area(best) ? box : best));
  const cx = (main[0] + main[2]) / 2;
  const cy = (main[1] + main[3]) / 2;
  const near = boxes.filter((b) => Math.hypot((b[0] + b[2]) / 2 - cx, (b[1] + b[3]) / 2 - cy) <= 10 + Math.max(main[2] - main[0], main[3] - main[1]) / 2);
  return [Math.min(...near.map((b) => b[0])), Math.min(...near.map((b) => b[1])), Math.max(...near.map((b) => b[2])), Math.max(...near.map((b) => b[3]))];
}
