// The 5 modules (Ask SatQuery removed 23 Dec; Home search asks instead) and their tabs (Naman, 15 Dec: "fewer modules, bigger impact").
// Every tab keeps its own page "key" (the old page path, e.g. "/flood"): the kept-alive page,
// its workspace, its saved place and its pop-ups all use that key, so nothing inside the old
// pages had to change. The browser shows the new address (e.g. /floods/risk).
// No imports on purpose: the tests run this file directly with Node.

export type ModuleTab = { slug: string; key: string; label: string };
export type ModuleSection = { base: string; title: string; tabs: ModuleTab[] };

export const SECTIONS: ModuleSection[] = [
  {
    base: "/floods",
    title: "Floods",
    tabs: [
      { slug: "", key: "/flood", label: "Flooded now" },
      { slug: "risk", key: "/flood-risk", label: "Flood risk" },
      { slug: "monsoon", key: "/monsoon", label: "Rainy season" },
      { slug: "radar", key: "/radar", label: "Radar measurements" },
    ],
  },
  {
    base: "/farms",
    title: "Farms & crops",
    tabs: [
      { slug: "", key: "/farm", label: "Field health" },
      { slug: "crop", key: "/crop-type", label: "Which crop" },
      { slug: "atlas", key: "/crop-atlas", label: "Where a crop grows" },
    ],
  },
  {
    base: "/land",
    title: "Land & change",
    tabs: [
      { slug: "", key: "/analysis", label: "Greenness today" },
      { slug: "change", key: "/change", label: "Before / after" },
      { slug: "types", key: "/landcover", label: "Land types" },
    ],
  },
  { base: "/night-lights", title: "Night lights", tabs: [{ slug: "", key: "/night-lights", label: "Night lights" }] },
  { base: "/city-report", title: "City report", tabs: [{ slug: "", key: "/city-report", label: "City report" }] },
];

/** Old addresses (before the 6 modules) and where they open now. */
export const LEGACY_REDIRECTS: Record<string, string> = {
  // Ask SatQuery was removed as a module (Naman, 23 Dec): the Home search box does its job now.
  "/ask": "/",
  "/ask/places": "/",
  "/query": "/",
  "/planet": "/",
  // My places (watched places + bell alerts) removed from the app (Naman, 23 Dec); backend kept.
  "/places": "/",
  "/flood": "/floods",
  "/flood-risk": "/floods/risk",
  "/monsoon": "/floods/monsoon",
  "/radar": "/floods/radar",
  "/farm": "/farms",
  "/crop-type": "/farms/crop",
  "/crop-atlas": "/farms/atlas",
  "/analysis": "/land",
  "/change": "/land/change",
  "/landcover": "/land/types",
  "/explore": "/",
  "/uploads": "/",
};

const clean = (pathname: string | null | undefined) =>
  (pathname || "/").split(/[?#]/)[0].replace(/\/+$/, "") || "/";

/** The address of a tab (first tab = the module's own address). */
export function tabUrl(section: ModuleSection, tab: ModuleTab): string {
  return tab.slug ? `${section.base}/${tab.slug}` : section.base;
}

/** Which module + tab an address opens, or null (Home, Reports, an old address...). */
export function findTab(pathname: string | null | undefined): { section: ModuleSection; tab: ModuleTab } | null {
  const path = clean(pathname);
  for (const section of SECTIONS) {
    for (const tab of section.tabs) if (tabUrl(section, tab) === path) return { section, tab };
  }
  return null;
}

/** The page key for an address: a tab's key, otherwise the cleaned address itself. */
export function pageKey(pathname: string | null | undefined): string {
  return findTab(pathname)?.tab.key ?? clean(pathname);
}

/** The address that shows a page key (so pop-ups and the AI Query hand-off open the right tab). */
export function urlForKey(key: string): string {
  for (const section of SECTIONS) {
    for (const tab of section.tabs) if (tab.key === key) return tabUrl(section, tab);
  }
  return key;
}

/** Where an old address now lives (query text kept), or null if it is not an old address. */
export function legacyTarget(pathname: string | null | undefined, search = ""): string | null {
  const target = LEGACY_REDIRECTS[clean(pathname)];
  if (!target) return null;
  return target === "/" ? "/" : target + (search && search !== "?" ? (search.startsWith("?") ? search : `?${search}`) : "");
}

/** Module title of a page key, for pop-ups ("Floods · Flood risk"). */
export function keyTitle(key: string): string | null {
  for (const section of SECTIONS) {
    for (const tab of section.tabs)
      if (tab.key === key) return section.tabs.length > 1 ? `${section.title} · ${tab.label}` : section.title;
  }
  return null;
}
