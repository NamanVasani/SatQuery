"use client";
// Keeps every module tab you opened alive (hidden) when you move to another tab or page, so a run
// keeps going and its result is still there when you come back (Naman, 12 Dec: "if I start
// one module I must be able to use the other modules too"). Each tab has its own workspace,
// keyed by its page key (lib/routes.ts), not by the address in the browser.
import { useEffect, useState, type ComponentType, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import dynamic from "next/dynamic";
import { findTab, legacyTarget, pageKey } from "@/lib/routes";
import ModuleTabs from "@/components/module-tabs";
import { PagePathContext, SatQueryProvider } from "@/components/satquery-provider";

// Loaded in the browser only, when first opened (some pages use browser-only map code).
const QueryPage = dynamic(() => import("@/components/module-pages/query"), { ssr: false });
const PlanetPage = dynamic(() => import("@/components/module-pages/planet"), { ssr: false });
const MonsoonPage = dynamic(() => import("@/components/module-pages/monsoon"), { ssr: false });
const OpticalPage = dynamic(() => import("@/components/module-pages/analysis"), { ssr: false });
const ChangePage = dynamic(() => import("@/components/module-pages/change"), { ssr: false });
const RadarPage = dynamic(() => import("@/components/module-pages/radar"), { ssr: false });
const FarmPage = dynamic(() => import("@/components/module-pages/farm"), { ssr: false });
const FloodPage = dynamic(() => import("@/components/module-pages/flood"), { ssr: false });
const LandcoverPage = dynamic(() => import("@/components/module-pages/landcover"), { ssr: false });
const NightLightsPage = dynamic(() => import("@/components/module-pages/night-lights"), { ssr: false });
const CityReportPage = dynamic(() => import("@/components/module-pages/city-report"), { ssr: false });
const CropTypePage = dynamic(() => import("@/components/module-pages/crop-type"), { ssr: false });
const CropAtlasPage = dynamic(() => import("@/components/module-pages/crop-atlas"), { ssr: false });
const FloodRiskPage = dynamic(() => import("@/components/module-pages/flood-risk"), { ssr: false });

/** Page key (lib/routes.ts) -> the tab's page. */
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
  "/crop-atlas": CropAtlasPage,
  "/flood-risk": FloodRiskPage,
};

export default function KeptPages({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const found = findTab(pathname);
  const key = found ? found.tab.key : null;
  const [opened, setOpened] = useState<string[]>(() => (key && KEPT[key] ? [key] : []));
  // Remember a newly opened tab (React's "adjust state while rendering" pattern).
  if (key && KEPT[key] && !opened.includes(key)) setOpened([...opened, key]);
  // An old address opened inside the app (an old link or bookmark): move to its new tab.
  const legacy = found ? null : legacyTarget(pathname, typeof window === "undefined" ? "" : window.location.search);
  useEffect(() => {
    if (legacy) router.replace(legacy);
  }, [legacy, router]);
  // Maps drawn while hidden have no size: tell them to measure again when their tab shows.
  useEffect(() => {
    const t = window.setTimeout(() => window.dispatchEvent(new Event("resize")), 60);
    return () => window.clearTimeout(t);
  }, [key]);
  return (
    <>
      {found && <ModuleTabs section={found.section} active={found.tab.key} />}
      {opened.map((p) => {
        const Page = KEPT[p];
        return (
          <div key={p} hidden={p !== key} className="kept-page">
            <PagePathContext.Provider value={p}>
              <SatQueryProvider pagePath={p}>
                <Page />
              </SatQueryProvider>
            </PagePathContext.Provider>
          </div>
        );
      })}
      {!found && !legacy && (
        <PagePathContext.Provider value={pageKey(pathname)}>
          <SatQueryProvider key={pageKey(pathname)} pagePath={pageKey(pathname)}>
            {children}
          </SatQueryProvider>
        </PagePathContext.Provider>
      )}
    </>
  );
}
