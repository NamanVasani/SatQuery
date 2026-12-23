"use client";
// The tab bar of a module (e.g. Floods: Flooded now · Flood risk · Rainy season · Radar).
// Each tab is a real address (/floods/risk), so links, reloads and the Back button work.
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { tabUrl, type ModuleSection } from "@/lib/routes";

export default function ModuleTabs({ section, active }: { section: ModuleSection; active: string }) {
  const row = useRef<HTMLDivElement>(null);
  // The tabs sit in one centred pill box right under the open page's title (owner, 24 Dec).
  // The page is loaded on demand, so watch for its title, then put a slot right after it.
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  useEffect(() => {
    const place = () => {
      const page = document.querySelector<HTMLElement>(`.kept-page[data-key="${CSS.escape(active)}"]`);
      const heading = page?.querySelector<HTMLElement>(".page-heading");
      if (!heading) return false;
      let box = heading.nextElementSibling as HTMLElement | null;
      if (!box?.classList.contains("module-tabs-slot")) {
        box = document.createElement("div");
        box.className = "module-tabs-slot";
        heading.insertAdjacentElement("afterend", box);
      }
      const found = box;
      window.requestAnimationFrame(() => setSlot(found));
      return true;
    };
    if (place()) return;
    const watch = new MutationObserver(() => {
      if (place()) watch.disconnect();
    });
    watch.observe(document.body, { childList: true, subtree: true });
    return () => watch.disconnect();
  }, [active]);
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
  return slot ? createPortal(bar, slot) : null;
}
