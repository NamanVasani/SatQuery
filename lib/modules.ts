import { ShieldAlert, Bot, Building2, CloudRain, Earth, FileDown, Layers3, MapPinned, Moon, Radio, Satellite, ScanSearch, Sprout, Upload, Waves, Wheat } from "lucide-react";

export const MODULES = [
  {
    href: "/query",
    title: "AI Query",
    description: "Ask a question in your own words and get the answer.",
    icon: Bot,
  },
  {
    href: "/planet",
    title: "Ask the Earth",
    description: "One question about many places, e.g. which big city lost the most greenery.",
    icon: Earth,
  },
  {
    href: "/monsoon",
    title: "Monsoon floods",
    description: "Weekly radar flood check of flood-prone Indian districts (June to September).",
    icon: CloudRain,
  },
  {
    href: "/analysis",
    title: "Optical Analysis",
    description: "Measure vegetation, leaf moisture, water, built-up and bare-soil signals from free satellite pictures.",
    icon: Satellite,
  },
  {
    href: "/change",
    title: "Historical Change",
    description: "Compare two years with before/after imagery and spectral change measurements.",
    icon: Layers3,
  },
  {
    href: "/radar",
    title: "SAR Radar",
    description: "Use satellite radar, even through clouds: water, vegetation and rough surfaces; changes between two dates (floods, forest loss, construction, crops, landslides); ships and oil-like patches at sea.",
    icon: Radio,
  },
  {
    href: "/farm",
    title: "Farm health",
    description: "Mark your field: crop greenness and leaf moisture over the season, weak patches and plain advice.",
    icon: Sprout,
  },
  {
    href: "/flood",
    title: "Flood check",
    description: "Is my area flooded? Radar compares the latest pass with the dry season, even through clouds.",
    icon: Waves,
  },
  {
    href: "/landcover",
    title: "Land Cover",
    description: "Estimate how much of an area is water, trees, built-up or other land.",
    icon: ScanSearch,
  },
  {
    href: "/night-lights",
    title: "Night lights",
    description: "See how bright an area is at night over the years, and spot blackouts (NASA Black Marble).",
    icon: Moon,
  },
  {
    href: "/city-report",
    title: "City report",
    description: "Compare a city across two years: greenery, built-up, water, heat, night lights and a score.",
    icon: Building2,
  },
  {
    href: "/crop-type",
    title: "Crop type",
    description: "Pick any major crop: a map of where it is grown now and where it could grow, by state and district. Plus our own model to identify the crop in an Indian field.",
    icon: Wheat,
  },
  {
    href: "/flood-risk",
    title: "Flood risk",
    description: "See how likely an area is to flood in a heavy monsoon, from past flood maps (India sample regions).",
    icon: ShieldAlert,
  },
  {
    href: "/uploads",
    title: "GeoTIFF Uploads",
    description:
      "Analyze your own satellite or aerial image file. It is not shared with anyone.",
    icon: Upload,
  },
  {
    href: "/places",
    title: "My Places",
    description: "Watch up to 5 places and get an alert when a new satellite image shows a change.",
    icon: MapPinned,
  },
  {
    href: "/reports",
    title: "Reports",
    description: "Every analysis you ran: open it again, download a PDF or delete it.",
    icon: FileDown,
  },
];
export const ANALYSIS_ROUTES = {
  current: "/analysis",
  change: "/change",
  sar: "/radar",
  landcover: "/landcover",
} as const;
export type AnalysisMode = keyof typeof ANALYSIS_ROUTES;
