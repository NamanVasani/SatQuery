import { Bot, Building2, FileDown, Layers3, MapPinned, Moon, Sprout, Waves } from "lucide-react";
import { SECTIONS } from "@/lib/routes";

const ICONS: Record<string, typeof Bot> = {
  "/ask": Bot,
  "/floods": Waves,
  "/farms": Sprout,
  "/land": Layers3,
  "/night-lights": Moon,
  "/city-report": Building2,
};

const DESCRIPTIONS: Record<string, string> = {
  "/ask": "Ask a question in your own words, about one area or many places at once.",
  "/floods": "Is it flooded now, how likely is it to flood, floods in the rainy season and radar measurements. Any country.",
  "/farms": "Field health over the season, which crop a field grows, and where a crop grows.",
  "/land": "Greenness today, before / after two years, and how much land is water, trees or built-up.",
  "/night-lights": "How bright a country or state is at night over the years, and blackouts (NASA Black Marble).",
  "/city-report": "Compare any city across two years: built-up land, trees, water, heat, night lights, flood risk and a score.",
};

/** The 6 analysis modules, in sidebar order. */
export const MODULES = SECTIONS.map((section) => ({
  href: section.base,
  title: section.title,
  description: DESCRIPTIONS[section.base] ?? "",
  icon: ICONS[section.base] ?? Bot,
}));

/** Account pages, shown under the modules. */
export const ACCOUNT_PAGES = [
  {
    href: "/reports",
    title: "Reports",
    description: "Every analysis you ran: open it again, download a PDF or delete it.",
    icon: FileDown,
  },
  {
    href: "/places",
    title: "My places",
    description: "Watch up to 5 places and get an alert when a new satellite image shows a change.",
    icon: MapPinned,
  },
];

/** AI Query plan mode -> the page key of the tab that runs it (see lib/routes.ts). */
export const ANALYSIS_ROUTES = {
  current: "/analysis",
  change: "/change",
  sar: "/radar",
  landcover: "/landcover",
} as const;
export type AnalysisMode = keyof typeof ANALYSIS_ROUTES;
