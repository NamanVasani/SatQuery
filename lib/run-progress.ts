// Honest waiting: a time range measured on real runs (15 Dec 2026, backup satellite source, about
// 0.8 MB/s link) and plain one-line summaries of land-cover results.
import { boxAreaKm2 } from "./result-summary.ts";

type BBox = [number, number, number, number];
export type ProgressMode = "current" | "change" | "landcover" | "sar" | "flood" | "floodrisk" | "farm" | "crop" | "night" | "nightcountry" | "city";

// Seconds = base + per km² (first run for a place; a repeat of the same box is much faster).
// Measured (first runs): land types 10 km 22-30 s, 20 km 34-75 s, 50 km 65 s; before/after 20 km
// 30-50 s for the numbers. Cloudy places need extra dates, so the range is wide on purpose.
const COST: Record<ProgressMode, { base: number; perKm2: number }> = {
  landcover: { base: 25, perKm2: 0.025 },
  change: { base: 25, perKm2: 0.045 },
  current: { base: 12, perKm2: 0.015 },
  sar: { base: 20, perKm2: 0.02 },
  // Floods (measured 15 Dec 2026, backup satellite source): radar flood check 10 km 40-110 s, 20 km up
  // to ~3.5 min (two radar pictures + terrain + optical check); flood risk 25-50 km 8-12 s (free global maps).
  flood: { base: 45, perKm2: 0.15 },
  floodrisk: { base: 6, perKm2: 0.0012 },
  // Farms (measured 15 Dec 2026, direct free-archive reads, first runs): field health 1 km 7-13 s,
  // 20 km 31-39 s for 6 months; crop map: see docs/MODEL_ACCURACY.md.
  farm: { base: 12, perKm2: 0.05 },
  crop: { base: 20, perKm2: 0.05 },
  // Night lights (measured 16 Dec 2026, NASA's free daily pictures, first runs of 11 years): see
  // docs/MODEL_ACCURACY.md. Size barely matters: the time is the number of NASA pictures fetched.
  night: { base: 12, perKm2: 0 },
  nightcountry: { base: 18, perKm2: 0 },
  // City report (measured 16 Dec 2026, first runs, 13 cities): 25-75 s, the two years' Landsat pictures
  // being the slow part; a repeat of the same city and years is instant.
  city: { base: 30, perKm2: 0.012 },
};

function round5(seconds: number) {
  return Math.max(5, Math.round(seconds / 5) * 5);
}

/** Usual waiting time for this box as [low, high] seconds. */
export function estimateSeconds(mode: ProgressMode, bbox: BBox): [number, number] {
  const { base, perKm2 } = COST[mode];
  const typical = base + perKm2 * Math.min(boxAreaKm2(bbox), 50_000);
  return [round5(typical * 0.55), round5(typical * 2)];
}

/** "about 20–40 seconds" or "about 1–2 minutes". */
export function formatEstimate([low, high]: [number, number]): string {
  if (high < 90) return `about ${low}–${high} seconds`;
  const minutes = (s: number) => Math.max(1, Math.round(s / 60));
  return minutes(low) === minutes(high) ? `about ${minutes(high)} minute${minutes(high) > 1 ? "s" : ""}` : `about ${minutes(low)}–${minutes(high)} minutes`;
}

type LandClass = { label: string; fraction: number; name?: string | null };
const PLAIN: Record<string, string> = {
  other_land: "open land",
  artificial_surface: "built-up land",
  woody_vegetation: "trees and shrubs",
  water: "water",
};

/** One plain sentence: what most of the area is, then what comes next. */
export function landcoverHeadline(classes: LandClass[]): string {
  const sorted = [...classes].sort((a, b) => b.fraction - a.fraction);
  const [first, second] = sorted;
  if (!first) return "No land types could be measured here.";
  const pct = (c: LandClass) => `${Math.round(c.fraction * 100)}%`;
  const lead = first.fraction >= 0.5 ? "Mostly" : "Largest share:";
  const tail = second && second.fraction >= 0.05 ? `, then ${PLAIN[second.label] ?? second.label} (${pct(second)})` : "";
  return `${lead} ${PLAIN[first.label] ?? first.label} (${pct(first)})${tail}.`;
}

/** What the mix means for a normal person (city, farmland, forest, lake or mixed). */
export function landcoverMeaning(classes: LandClass[]): string {
  const share = (label: string) => classes.find((c) => c.label === label)?.fraction ?? 0;
  const built = share("artificial_surface"), trees = share("woody_vegetation"), water = share("water"), open = share("other_land");
  if (water >= 0.5) return "This box is mostly water: a lake, river, reservoir or the sea.";
  if (built >= 0.3 && trees >= 0.3 && built + trees >= 0.7) return "A green town or city: many trees and gardens between the buildings.";
  if (built >= 0.5) return trees >= 0.2 ? "A built-up town or city with a good amount of green cover." : "A dense built-up area with little green cover.";
  if (trees >= 0.5) return "Mostly green cover: forest, plantations or tree-lined land.";
  if (open >= 0.5) return "Mostly open land: farm fields, grassland or bare/dry ground. This class is the hardest for the model, so check the picture.";
  return "A mixed area: no single land type covers half of it.";
}

/** When our estimate and the official map disagree a lot, say which one to trust (honest, plain). */
export function landcoverTrustNote(agreement: number | null | undefined): string {
  if (agreement == null || agreement >= 0.6) return "";
  return ` Our estimate agrees with the official ESA map on only ${Math.round(agreement * 100)}% of this area. For fields, grassland and bare ground the official map is usually more reliable; ours is newer, so it can show recent building or clearing.`;
}
