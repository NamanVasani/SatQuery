import { Bot, CloudRain, FileDown, Earth, Layers3, Radio, Satellite, ScanSearch, Upload } from "lucide-react";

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
    description: "Measure vegetation, leaf moisture, water, built-up and bare-soil signals from Sentinel-2 imagery.",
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
    description: "Use Sentinel-1 radar to find surface water, vegetation-like signals and rough surfaces, even through clouds.",
    icon: Radio,
  },
  {
    href: "/landcover",
    title: "Land Cover",
    description: "Estimate how much of an area is water, trees, built-up or other land.",
    icon: ScanSearch,
  },
  {
    href: "/uploads",
    title: "GeoTIFF Uploads",
    description:
      "Analyze your own satellite or aerial image file. It stays on this computer.",
    icon: Upload,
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
