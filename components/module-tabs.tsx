"use client";
// The tab bar of a module (e.g. Floods: Flooded now · Flood risk · Monsoon season · Radar).
// Each tab is a real address (/floods/risk), so links, reloads and the Back button work.
import Link from "next/link";
import { tabUrl, type ModuleSection } from "@/lib/routes";

export default function ModuleTabs({ section, active }: { section: ModuleSection; active: string }) {
  if (section.tabs.length < 2) return null;
  return (
    <nav className="module-tabs" aria-label={`${section.title} tabs`}>
      <span className="module-tabs-title">{section.title}</span>
      <div className="module-tabs-row">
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
