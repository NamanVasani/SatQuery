"use client";
// The tab bar of a module (e.g. Floods: Flooded now · Flood risk · Rainy season · Radar).
// Each tab is a real address (/floods/risk), so links, reloads and the Back button work.
import Link from "next/link";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { tabUrl, type ModuleSection } from "@/lib/routes";

export default function ModuleTabs({ section, active }: { section: ModuleSection; active: string }) {
  const row = useRef<HTMLDivElement>(null);
  // Wide screens: the tabs sit as pills in the top bar (owner's pictures, 23 Dec).
  const slot = useSyncExternalStore(
    () => () => {},
    () => document.getElementById("topbar-tabs"),
    () => null,
  );
  // Phone: fade the edge that has more tabs past it, so people can see the row scrolls.
  const [more, setMore] = useState({ left: false, right: false });
  useEffect(() => {
    const box = row.current;
    if (!box) return;
    const update = () => {
      const left = box.scrollLeft > 4;
      const right = box.scrollLeft + box.clientWidth < box.scrollWidth - 4;
      setMore((old) => (old.left === left && old.right === right ? old : { left, right }));
    };
    update();
    box.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    return () => {
      box.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
    };
  }, [active, section, slot]);
  // Phone: the tab row scrolls sideways; keep the open tab in view (only the row moves, never the page).
  useEffect(() => {
    const box = row.current;
    const current = box?.querySelector<HTMLElement>("[aria-current='page']");
    if (!box || !current || box.scrollWidth <= box.clientWidth) return;
    box.scrollLeft = current.offsetLeft - box.offsetLeft - (box.clientWidth - current.offsetWidth) / 2;
  }, [active, slot]);
  if (section.tabs.length < 2) return null;
  const bar = (
    <nav className="module-tabs" aria-label={`${section.title} tabs`}>
      <span className="module-tabs-title">{section.title}</span>
      <div
        className="module-tabs-row"
        ref={row}
        data-more-left={more.left || undefined}
        data-more-right={more.right || undefined}
      >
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
  return slot ? createPortal(bar, slot) : bar;
}
