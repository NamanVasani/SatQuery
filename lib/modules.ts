import { Bot, FileDown, Layers3, Radio, Satellite, ScanSearch, Upload } from "lucide-react";

export const MODULES = [
  {
    href: "/query",
    title: "AI Query",
    description: "Ask a question. The local LLM selects a supported analysis tool.",
    icon: Bot,
  },
  {
    href: "/analysis",
    title: "Optical Analysis",
    description: "Measure vegetation, water and built-up signals from Sentinel-2 imagery.",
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
    description: "Inspect terrain-corrected Sentinel-1 VV/VH backscatter.",
    icon: Radio,
  },
  {
    href: "/landcover",
    title: "DL Land Cover",
    description: "Explore experimental local segmentation and its validation limits.",
    icon: ScanSearch,
  },
  {
    href: "/uploads",
    title: "GeoTIFF Uploads",
    description:
      "Analyze a georeferenced RGB GeoTIFF locally, without sending the file to a provider.",
    icon: Upload,
  },
  {
    href: "/reports",
    title: "Reports & Evidence",
    description: "Review your latest result, contributing satellite sources and JSON export.",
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
