// The light server (SATQUERY_LIGHT_SERVER=1 on the API): a small free host. Its checks run live for any place, one at
// a time and with smaller pictures; a few ready places also have saved real results from the full version. The API
// says so when you sign in ("light": true, "live": the pages that run live); on the full version nothing in this
// file changes anything.
import { API_URL, apiFetch } from "./api.ts";
import { setLongRuns } from "./long-run.ts";

export type ReadyBox = [number, number, number, number];
/** One ready place: what its button says and what the page needs to ask the same question again. */
export type ReadyPlace = {
  id: string;
  /** Page key (lib/routes.ts), e.g. "/flood-risk". */
  page: string;
  name: string;
  country: string;
  iso3: string;
  /** What the button says under the place name. */
  about: string;
  /** "27 December 2026" */
  recorded_on: string;
  /** Missing = the whole country. */
  box?: ReadyBox;
  date_from?: string;
  date_to?: string;
  question?: string;
  scene_questions?: string[];
  /** Radar: the water check with both pictures was recorded too. */
  both?: boolean;
  index?: "ndvi" | "ndwi" | "ndbi";
  before_year?: number;
  after_year?: number;
  start_year?: number;
  end_year?: number;
  months?: number;
  year?: number;
  crop?: string;
};

let light = false;
export function setLightServer(value: boolean) {
  light = value;
  setLongRuns(value);
}
export const isLightServer = () => light;

/** A light server's "not here" or "busy" answer: shown as a calm note, never as a failure. */
export const isCalmRefusal = (message: string) =>
  light && /needs the full version|free (version|server)|took too long|smaller square|busy with other people|already have a check running|You have used today|other PDFs|last PDF is still/i.test(message);

/** A live check here waits for its turn and runs on a small machine: allow for both. */
export const liveTimeout = (milliseconds: number) => (light ? Math.max(milliseconds, 900_000) : milliseconds);

/** What the light server measures more coarsely than the full version, said on the page and in saved reports.
    "" = the same measurement (flood risk, field health, crop atlas, night lights of a city). By page key or by the module name of a report. */
export function coarserLine(what: string): string {
  if (!light) return "";
  if (/crop-type|Crop type/.test(what))
    return "This free version measures 180 × 180 squares (the full version 300 × 300), so small fields can be missed.";
  if (/flood-risk|Flood risk|farm|Farm|crop-atlas|Crop map|night-lights|Night lights/.test(what)) return "";
  return "This free version makes pictures 1,024 points wide (the full version 1,920), so very small details can be missing.";
}
/** The full version's words for a step or a picture, true for this server too. */
export const pictureWords = (text: string) => (light ? text.replace("Full HD ", "") : text);

let list: Promise<ReadyPlace[]> | null = null;
/** Every ready place (asked once per visit; asked again after a failure). */
export function readyPlaces(): Promise<ReadyPlace[]> {
  if (!light) return Promise.resolve([]);
  list ??= apiFetch(`${API_URL}/api/ready`)
    .then(async (response) => {
      if (!response.ok) throw new Error(String(response.status));
      return ((await response.json()) as { places: ReadyPlace[] }).places;
    })
    .catch(() => {
      list = null;
      return [];
    });
  return list;
}

/** The honest line under the buttons. */
export function readyNote(recordedOn: string) {
  return `These open saved real results${recordedOn ? ` from ${recordedOn}` : ""}. You can also check your own place live, below.`;
}

/** The line kept with every report saved from a recording. */
export const savedLine = (day: string) => `Saved real result from ${day}, not a new check.`;

/** The day a saved answer was recorded, "" for a fresh one (and always on the full version). */
export function savedOn(response: Response): string {
  const day = light ? response.headers.get("X-SatQuery-Saved") : null;
  return day ? new Date(`${day}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }) : "";
}

type AskedPlan = {
  page: string;
  place: { name: string; country: string; center: [number, number]; kind?: string } | null;
  index: string | null;
  before_year: number | null;
  after_year: number | null;
  crop: string | null;
};

/** The ready place that answers a question asked on Home, if there is one: same page, place, years and signal. */
export function readyFor(plan: AskedPlan, places: readonly ReadyPlace[]): ReadyPlace | null {
  const asked = plan.place;
  if (!asked) return null;
  const [lat, lon] = asked.center;
  const same = (a: string, b: string) => a.trim().toLocaleLowerCase() === b.trim().toLocaleLowerCase();
  const from = (p: ReadyPlace) => p.before_year ?? p.start_year;
  const to = (p: ReadyPlace) => p.after_year ?? p.end_year;
  return (
    places.find((p) => {
      if (p.page !== plan.page) return false;
      if (p.crop) return p.crop === plan.crop && p.iso3 === asked.country;
      const inside = p.box && lon >= p.box[0] && lon <= p.box[2] && lat >= p.box[1] && lat <= p.box[3];
      if (p.box ? !inside && !(same(p.name, asked.name) && p.iso3 === asked.country) : !same(p.country, asked.name)) return false;
      if (plan.index && p.index && plan.index !== p.index) return false;
      if (plan.before_year && from(p) && plan.before_year !== from(p)) return false;
      return !(plan.after_year && to(p) && plan.after_year !== to(p));
    }) ?? null
  );
}

/** The box with room around it, so the map shows where the square sits. */
export function aroundBox([w, s, e, n]: ReadyBox): ReadyBox {
  const dx = e - w, dy = n - s;
  return [w - dx, s - dy, e + dx, n + dy];
}

/** Side of a square box in metres, to the nearest 100 m. */
export const boxSide = ([, s, , n]: ReadyBox) => Math.round(((n - s) * 110_574) / 100) * 100;
