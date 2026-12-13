// Per-module place memory: every module page has its own country / place / box.
// No imports on purpose: the tests run this file directly with Node.

export const LOCATION_STORAGE_PREFIX = "satquery.location.v1:";

/** The page a location belongs to ("/farm", "/analysis", "/" for Home). */
export function locationKey(pathname: string | null | undefined): string {
  const clean = (pathname || "/").split(/[?#]/)[0].replace(/\/+$/, "");
  return clean || "/";
}

type Box = [number, number, number, number];

const isBox = (value: unknown): value is Box =>
  Array.isArray(value) && value.length === 4 && value.every((v) => typeof v === "number" && Number.isFinite(v));

/** Read every saved module location; anything broken is dropped (never crashes the page). */
export function readLocations<T extends { bbox: Box }>(
  storage: Pick<Storage, "length" | "key" | "getItem"> | null | undefined,
  defaults: T,
): Record<string, T> {
  const out: Record<string, T> = {};
  if (!storage) return out;
  for (let i = 0; i < storage.length; i++) {
    const name = storage.key(i);
    if (!name || !name.startsWith(LOCATION_STORAGE_PREFIX)) continue;
    try {
      const value = JSON.parse(storage.getItem(name) ?? "null") as Partial<T> | null;
      if (!value || !isBox(value.bbox)) continue;
      out[name.slice(LOCATION_STORAGE_PREFIX.length)] = { ...defaults, ...value, locationError: "" };
    } catch {
      // ignore a damaged entry
    }
  }
  return out;
}

/**
 * Forget places saved by older versions (and any box keys with the given prefixes).
 * Every page now opens empty on a new visit, so nothing old should come back.
 */
export function clearSavedLocations(
  storage: Pick<Storage, "length" | "key" | "removeItem"> | null | undefined,
  extraPrefixes: string[] = [],
): void {
  if (!storage) return;
  const prefixes = [LOCATION_STORAGE_PREFIX, ...extraPrefixes];
  try {
    const names: string[] = [];
    for (let i = 0; i < storage.length; i++) {
      const name = storage.key(i);
      if (name && prefixes.some((prefix) => name.startsWith(prefix))) names.push(name);
    }
    for (const name of names) storage.removeItem(name);
  } catch {
    // storage blocked: nothing to clear
  }
}

/** Save each module's location under its own key (error text is not saved). */
export function writeLocations<T extends object>(
  storage: Pick<Storage, "setItem"> | null | undefined,
  locations: Record<string, T>,
): void {
  if (!storage) return;
  for (const [key, value] of Object.entries(locations)) {
    try {
      storage.setItem(LOCATION_STORAGE_PREFIX + key, JSON.stringify({ ...value, locationError: "" }));
    } catch {
      // storage full or blocked: memory still works for this visit
    }
  }
}

/**
 * The server state / province this page chose earlier, read back from its saved place text
 * ("Sindh, Pakistan"), so the choice survives a reload exactly like the built-in states.
 */
export function savedRegion<R extends { name: string }>(regions: R[], place: string, countryName: string): R | null {
  const text = (place || "").trim().toLocaleLowerCase();
  if (!text || !countryName) return null;
  return regions.find((region) => `${region.name}, ${countryName}`.toLocaleLowerCase() === text) ?? null;
}
