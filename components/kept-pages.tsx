"use client";
// Keeps every module page you opened alive (hidden) when you move to another page, so a run
// keeps going and its result is still there when you come back (Naman, 12 Dec: "if I start
// one module I must be able to use the other modules too"). Each page has its own workspace.
import { useEffect, useState, type ComponentType, type ReactNode } from "react";
import { usePathname } from "next/navigation";
import dynamic from "next/dynamic";
import { locationKey } from "@/lib/module-location";
import { PagePathContext, SatQueryProvider } from "@/components/satquery-provider";

// Loaded in the browser only, when first opened (some pages use browser-only map code).
const QueryPage = dynamic(() => import("@/app/query/page"), { ssr: false });
const PlanetPage = dynamic(() => import("@/app/planet/page"), { ssr: false });
const MonsoonPage = dynamic(() => import("@/app/monsoon/page"), { ssr: false });
const OpticalPage = dynamic(() => import("@/app/analysis/page"), { ssr: false });
const ChangePage = dynamic(() => import("@/app/change/page"), { ssr: false });
const RadarPage = dynamic(() => import("@/app/radar/page"), { ssr: false });
const FarmPage = dynamic(() => import("@/app/farm/page"), { ssr: false });
const FloodPage = dynamic(() => import("@/app/flood/page"), { ssr: false });
const LandcoverPage = dynamic(() => import("@/app/landcover/page"), { ssr: false });
const NightLightsPage = dynamic(() => import("@/app/night-lights/page"), { ssr: false });
const CityReportPage = dynamic(() => import("@/app/city-report/page"), { ssr: false });
const CropTypePage = dynamic(() => import("@/app/crop-type/page"), { ssr: false });
const FloodRiskPage = dynamic(() => import("@/app/flood-risk/page"), { ssr: false });
const UploadsPage = dynamic(() => import("@/app/uploads/page"), { ssr: false });

const KEPT: Record<string, ComponentType> = {
  "/query": QueryPage,
  "/planet": PlanetPage,
  "/monsoon": MonsoonPage,
  "/analysis": OpticalPage,
  "/change": ChangePage,
  "/radar": RadarPage,
  "/farm": FarmPage,
  "/flood": FloodPage,
  "/landcover": LandcoverPage,
  "/night-lights": NightLightsPage,
  "/city-report": CityReportPage,
  "/crop-type": CropTypePage,
  "/flood-risk": FloodRiskPage,
  "/uploads": UploadsPage,
};

export default function KeptPages({ children }: { children: ReactNode }) {
  const path = locationKey(usePathname());
  const [opened, setOpened] = useState<string[]>(() => (KEPT[path] ? [path] : []));
  // Remember a newly opened module page (React's "adjust state while rendering" pattern).
  if (KEPT[path] && !opened.includes(path)) setOpened([...opened, path]);
  // Maps drawn while hidden have no size: tell them to measure again when their page shows.
  useEffect(() => {
    const t = window.setTimeout(() => window.dispatchEvent(new Event("resize")), 60);
    return () => window.clearTimeout(t);
  }, [path]);
  return (
    <>
      {opened.map((p) => {
        const Page = KEPT[p];
        return (
          <div key={p} hidden={p !== path} className="kept-page">
            <PagePathContext.Provider value={p}>
              <SatQueryProvider pagePath={p}>
                <Page />
              </SatQueryProvider>
            </PagePathContext.Provider>
          </div>
        );
      })}
      {!KEPT[path] && (
        <PagePathContext.Provider value={path}>
          <SatQueryProvider key={path} pagePath={path}>
            {children}
          </SatQueryProvider>
        </PagePathContext.Provider>
      )}
    </>
  );
}
