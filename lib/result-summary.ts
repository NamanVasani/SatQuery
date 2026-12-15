// Plain-English "at a glance" numbers for results. Everything here is computed from the real
// measurement the API returned (shares of clear pixels and the analysed box); nothing is invented.

export type BBox = [number, number, number, number];

/** Area of a west/south/east/north box in km² (small-box approximation, good to ~1%). */
export function boxAreaKm2(bbox: BBox): number {
  const [west, south, east, north] = bbox;
  const latMid = ((south + north) / 2) * (Math.PI / 180);
  return Math.abs(east - west) * 111.32 * Math.cos(latMid) * Math.abs(north - south) * 110.57;
}

export function formatKm2(km2: number): string {
  if (km2 >= 100) return `${Math.round(km2).toLocaleString("en-IN")} km²`;
  if (km2 >= 1) return `${km2.toFixed(1)} km²`;
  if (km2 >= 0.01) return `${km2.toFixed(2)} km² (${Math.round(km2 * 100)} ha)`;
  return `${(km2 * 100).toFixed(1)} ha`;
}

type Level = [number, string];
// Upper bound (share 0-1) → what it means, per optical index. Shares are of clear pixels.
const MEANING: Record<string, Level[]> = {
  ndvi: [
    [0.1, "Very little greenery: the area is mostly buildings, water, rock or bare ground."],
    [0.3, "Some greenery: scattered trees, parks or crops among other land."],
    [0.6, "A good amount of greenery: plants cover a large part of the area."],
    [1.01, "Mostly green: plants, crops or forest cover most of the area."],
  ],
  ndmi: [
    [0.1, "Plants look well watered: hardly any show dry-leaf signs."],
    [0.3, "Some plants look dry: worth watching if there has been no rain."],
    [1.01, "Many plants look dry or stressed: likely drought, harvest time or dry season."],
  ],
  ndwi: [
    [0.01, "Almost no surface water in this area."],
    [0.1, "A little surface water: ponds, canals or a river."],
    [0.4, "A clear amount of water: lakes, rivers or flooded land."],
    [1.01, "Water covers most of the area."],
  ],
  mndwi: [
    [0.01, "Almost no open water in this area."],
    [0.1, "A little open water: ponds, canals or a river."],
    [0.4, "A clear amount of open water: lakes, rivers or flooded land."],
    [1.01, "Open water covers most of the area."],
  ],
  ndbi: [
    [0.1, "Mostly not built-up: fields, forest, water or open land."],
    [0.3, "Partly built-up: villages, suburbs or roads among other land."],
    [0.5, "About half built-up: town areas mixed with open land."],
    [0.7, "Mostly built-up, with some open land, parks or bare ground left."],
    [0.9, "Heavily built-up: a dense town or city area."],
    [1.01, "Almost all built-up: a dense city core."],
  ],
  bsi: [
    [0.1, "Little bare ground: the land is mostly covered."],
    [0.4, "Patches of bare ground: ploughed fields, building sites or dry land."],
    [1.01, "Mostly bare ground: desert, rock, quarry or freshly ploughed land."],
  ],
};

export function meaningFor(index: string, share: number): string {
  const levels = MEANING[index];
  if (!levels) return "";
  return (levels.find(([upper]) => share < upper) ?? levels[levels.length - 1])[1];
}

export type OpticalStats = {
  index: string;
  target_fraction: number;
  valid_fraction: number;
  region_fraction?: number | null;
};

/** % of the clear area and the matching km² estimate for an optical answer. */
export function opticalGlance(stats: OpticalStats, bbox: BBox | null | undefined) {
  const percent = stats.target_fraction * 100;
  const clearKm2 = bbox ? boxAreaKm2(bbox) * stats.valid_fraction : null;
  const km2 = clearKm2 === null ? null : clearKm2 * (stats.region_fraction ?? 1) * stats.target_fraction;
  return { percent, km2, clearKm2, meaning: meaningFor(stats.index, stats.target_fraction) };
}

const SIGNAL: Record<string, string> = {
  ndvi: "greenery",
  ndmi: "leaf moisture",
  ndwi: "surface water",
  mndwi: "open water",
  ndbi: "built-up land",
  bsi: "bare ground",
};

/** Net gain/loss in km² and a one-line verdict for a two-year change result. */
export function changeGlance(change: { index: string; estimated_gain_km2: number; estimated_loss_km2: number; stable_fraction: number }) {
  const net = change.estimated_gain_km2 - change.estimated_loss_km2;
  const signal = SIGNAL[change.index] ?? "the signal";
  const total = change.estimated_gain_km2 + change.estimated_loss_km2;
  const verdict =
    total < 0.01 || Math.abs(net) < 0.05 * Math.max(total, 0.01)
      ? `Little overall change in ${signal}: gains and losses roughly balance.`
      : net > 0
        ? `Overall, ${signal} increased by about ${formatKm2(net)}.`
        : `Overall, ${signal} decreased by about ${formatKm2(-net)}.`;
  return { net, verdict, stablePercent: change.stable_fraction * 100 };
}

type FarmPoint = { status: string; score?: number; month: string };

/** Score change from the first to the last clear month (null when fewer than two clear months). */
export function farmTrend(timeline: FarmPoint[]) {
  const ok = timeline.filter((p) => p.status === "ok" && typeof p.score === "number");
  if (ok.length < 2) return null;
  // Latest clear month against the one before it: the same comparison as the "crop is growing" /
  // "greenness dropped" notes, so the arrow never contradicts the text under it.
  const first = ok[ok.length - 2];
  const last = ok[ok.length - 1];
  const delta = (last.score as number) - (first.score as number);
  const direction = Math.abs(delta) < 5 ? "steady" : delta > 0 ? "improving" : "declining";
  return { delta, direction, fromMonth: first.month, toMonth: last.month } as const;
}

/** For a city metric change: is a rise good, bad or neutral for residents? */
export function cityChangeTone(metric: "greenery_pp" | "trees_pp" | "built_pp" | "water_pp" | "farmland_pp" | "heat_c" | "lights", delta: number | null | undefined) {
  // Under half a point (or half a degree) is map or weather noise: no colour.
  if (delta === null || delta === undefined || Math.abs(delta) < 0.5) return "neutral";
  const goodWhenUp = metric === "greenery_pp" || metric === "trees_pp" || metric === "water_pp";
  const badWhenUp = metric === "heat_c";
  if (goodWhenUp) return delta > 0 ? "good" : "bad";
  if (badWhenUp) return delta > 0 ? "bad" : "good";
  return "neutral"; // more buildings or lights = growth, not good or bad by itself
}

/** A plain message for a failed scene search: the server's own reason, never "Scene search failed (422):". */
export function sceneSearchError(status: number, detail: string): string {
  const reason = detail.trim().replace(/^Value error,\s*/i, "");
  if (reason) return /[.!?]$/.test(reason) ? reason : `${reason}.`;
  if (status === 422) return "Those dates or that area cannot be searched. Check the dates (not in the future) and the box, then try again.";
  return "The satellite picture search did not answer. Try again in a minute.";
}

/** Shown when no pictures exist because the whole box is open sea (no country under any corner or the centre). */
export const OPEN_SEA_MESSAGE =
  "This box is in the open sea, far from land. Sentinel-2 does not take land pictures out here, so there is nothing to analyse. Move the box onto land or the coast.";

/** Crop calendar sentence that never says "Green-up 19 Feb, peak 19 Feb". */
export function phenologyText(greenUp: string, peak: string, dryDown: string, greenUpDay: number, peakDay: number): string {
  const harvest = dryDown && dryDown !== peak ? `, harvest / dry-down ${dryDown}` : "";
  if (!greenUp || Math.abs(peakDay - greenUpDay) < 8)
    return `The crop was already green at the first clear date; greenest around ${peak}${harvest}.`;
  return `Green-up ${greenUp}, peak ${peak}${harvest}.`;
}
