// Turns the bundled Natural Earth GeoJSON files into searchable place options.
import { geometryBBox } from "@/lib/geography";
import type { AreaCity } from "@/lib/area-description";
import type { BBox, GazetteerFeature, PlaceOption } from "./types";

const MAX_AOI_DEGREES = 2;

/** Use the full outline when it fits the API's 2° limit; otherwise a sample box. */
export function analysisBox(outline: BBox | null, sample: BBox): [BBox, boolean] {
  if (
    outline &&
    outline[2] - outline[0] <= MAX_AOI_DEGREES &&
    outline[3] - outline[1] <= MAX_AOI_DEGREES &&
    outline[0] < outline[2]
  )
    return [outline, true];
  return [sample, false];
}

export const nearbyBBox = (longitude: number, latitude: number, delta: number): BBox => [
  Math.max(-180, longitude - delta),
  Math.max(-90, latitude - delta * 0.82),
  Math.min(180, longitude + delta),
  Math.min(90, latitude + delta * 0.82),
];

type Collection = { features: GazetteerFeature[] };

function outlineOption(
  feature: GazetteerFeature,
  point: { lat: number; lon: number },
  sampleDelta: number,
  viewDelta: number,
) {
  const outline = geometryBBox(feature.geometry?.coordinates);
  const [bbox, coversWhole] = analysisBox(outline, nearbyBBox(point.lon, point.lat, sampleDelta));
  return { bbox, coversWhole, viewBounds: outline ?? nearbyBBox(point.lon, point.lat, viewDelta) };
}

export function countryOptions(countries: Collection): PlaceOption[] {
  return countries.features.flatMap((feature) => {
    const p = feature.properties;
    const lat = Number(p.LABEL_Y);
    const lon = Number(p.LABEL_X);
    const name = String(p.NAME ?? "");
    if (!name || !Number.isFinite(lat) || !Number.isFinite(lon)) return [];
    return [{
      label: `${name} — country`,
      center: [lat, lon] as [number, number],
      ...outlineOption(feature, { lat, lon }, 0.4, 5),
      zoom: 4,
      kind: "country" as const,
      country: String(p.ADM0_A3 ?? ""),
      countryName: name,
    }];
  });
}

export function stateOptions(states: Collection): PlaceOption[] {
  return states.features.flatMap((feature) => {
    const p = feature.properties;
    const lat = Number(p.latitude);
    const lon = Number(p.longitude);
    const name = String(p.name ?? "");
    const country = String(p.admin ?? "");
    if (!name || !Number.isFinite(lat) || !Number.isFinite(lon)) return [];
    return [{
      label: `${name}, ${country} — state/province`,
      center: [lat, lon] as [number, number],
      ...outlineOption(feature, { lat, lon }, 0.22, 1.5),
      zoom: 6,
      kind: "state" as const,
      country: String(p.adm0_a3 ?? ""),
      countryName: country,
    }];
  });
}

export function cityOptions(cities: Collection): PlaceOption[] {
  const options = cities.features.flatMap((feature) => {
    const p = feature.properties;
    const lat = Number(p.latitude);
    const lon = Number(p.longitude);
    const name = String(p.name ?? "");
    const country = String(p.adm0name ?? "");
    if (!name || !Number.isFinite(lat) || !Number.isFinite(lon)) return [];
    return [{
      label: `${name}, ${country} — city`,
      center: [lat, lon] as [number, number],
      bbox: nearbyBBox(lon, lat, 0.065),
      coversWhole: false,
      viewBounds: nearbyBBox(lon, lat, 0.12),
      zoom: 9,
      kind: "city" as const,
      country: String(p.adm0_a3 ?? ""),
      countryName: country,
    }];
  });
  // Disambiguate same-named cities in one country by their coordinates.
  const counts = new Map<string, number>();
  options.forEach((option) => counts.set(option.label, (counts.get(option.label) ?? 0) + 1));
  return options.map((option) =>
    counts.get(option.label)! > 1
      ? {
          ...option,
          label: option.label.replace(
            " — city",
            ` (${option.center[0].toFixed(3)}, ${option.center[1].toFixed(3)}) — city`,
          ),
        }
      : option,
  );
}

export function areaCities(cities: Collection): AreaCity[] {
  return cities.features.flatMap((feature) => {
    const p = feature.properties;
    const lat = Number(p.latitude);
    const lon = Number(p.longitude);
    return Number.isFinite(lat) && Number.isFinite(lon) && p.name
      ? [{ name: String(p.name), admin1: String(p.adm1name ?? ""), country: String(p.adm0name ?? ""), lat, lon }]
      : [];
  });
}
