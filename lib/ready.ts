// The light server (SATQUERY_LIGHT_SERVER=1 on the API): a small free host. A few checks run live there for any
// place; the others show saved real results for a few ready places. The API says so when you sign in ("light":
// true, "live": the pages that run live); on the full version nothing in this file changes anything.
import { API_URL, apiFetch } from "./api.ts";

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
let livePages: readonly string[] = [];
export function setLightServer(value: boolean, live: readonly string[] = []) {
  light = value;
  livePages = live;
}
export const isLightServer = () => light;
/** Can this page check any place? Always on the full version; on the light server only the light checks. */
export const runsLive = (page: string) => !light || livePages.includes(page);

/** Whole countries need more memory than the light server has (Night lights is the page that offers them). */
export const answersLive = (plan: AskedPlan) =>
  runsLive(plan.page) && !(light && plan.page === "/night-lights" && plan.place?.kind === "country");

/** A light server's "not here" or "busy" answer: shown as a calm note, never as a failure. */
export const isCalmRefusal = (message: string) =>
  light && /needs the full version|free version|busy with other people|already have a check running|You have used today|other PDFs|last PDF is still/i.test(message);

/** A live check here waits for its turn and runs on a small machine: allow for both. */
export const liveTimeout = (milliseconds: number) => (light ? Math.max(milliseconds, 300_000) : milliseconds);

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
export function readyNote(recordedOn: string, live = false) {
  return `Saved real result${recordedOn ? ` from ${recordedOn}` : "s"}. ${live ? "You can also check your own place live, below." : "Checking your own place needs the full version of SatQuery."}`;
}

/** The line kept with every report saved from a recording. */
export const savedLine = (place: ReadyPlace) => `Saved real result from ${place.recorded_on}, not a new check.`;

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
