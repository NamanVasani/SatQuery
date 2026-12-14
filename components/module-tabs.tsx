"use client";
// The tab bar of a module (e.g. Floods: Flooded now · Flood risk · Monsoon season · Radar).
// Each tab is a real address (/floods/risk), so links, reloads and the Back button work.
import Link from "next/link";
import { useEffect, useRef } from "react";
import { tabUrl, type ModuleSection } from "@/lib/routes";

export default function ModuleTabs({ section, active }: { section: ModuleSection; active: string }) {
  const row = useRef<HTMLDivElement>(null);
  // Phone: the tab row scrolls sideways; keep the open tab in view (only the row moves, never the page).
  useEffect(() => {
    const box = row.current;
    const current = box?.querySelector<HTMLElement>("[aria-current='page']");
    if (!box || !current || box.scrollWidth <= box.clientWidth) return;
    box.scrollLeft = current.offsetLeft - box.offsetLeft - (box.clientWidth - current.offsetWidth) / 2;
  }, [active]);
  if (section.tabs.length < 2) return null;
  return (
    <nav className="module-tabs" aria-label={`${section.title} tabs`}>
      <span className="module-tabs-title">{section.title}</span>
      <div className="module-tabs-row" ref={row}>
        {section.tabs.map((tab) => (
          <Link
            key={tab.key}
            href={tabUrl(section, tab)}
            aria-current={tab.key === active ? "page" : undefined}
            className={tab.key === active ? "active" : undefined}
          >
            {tab.label}
          </Link>
        ))}
      </div>
    </nav>
  );
}
