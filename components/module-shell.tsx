"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Home, Satellite } from "lucide-react";
import type { ReactNode } from "react";
import { MODULES } from "@/lib/modules";
import { useSatQuery } from "@/components/satquery-provider";

export default function ModuleShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { status, place, hasSelectedLocation, cancelRun, areaDescription } = useSatQuery();
  const busy = status === "searching";
  return (
    <div className="modules-app">
      <header className="topbar">
        <Link
          className="brand-lockup"
          href="/"
          aria-label="SatQuery home"
          onClick={(event) => {
            if (busy) event.preventDefault();
          }}
        >
          <div className="brand-mark">
            <Satellite size={18} />
          </div>
          <div>
            <strong>SatQuery</strong>
            <span>AI</span>
          </div>
          <span className="mission-tag">MISSION CONTROL</span>
        </Link>
        <output className="workspace-status">
          {busy ? "Analysis in progress" : "Local workspace"}
          {busy && <button type="button" onClick={cancelRun}>Cancel analysis</button>}
        </output>
      </header>
      <div className="module-shell">
        <aside className="module-sidebar">
          <p className="nav-caption">ANALYSIS TOOLS</p>
          <nav className="module-nav" aria-label="Project modules">
            {[{ href: "/", title: "Home", icon: Home }, ...MODULES].map(
              ({ href, title, icon: Icon }) => (
                <Link
                  key={href}
                  href={href}
                  aria-current={pathname === href ? "page" : undefined}
                  aria-disabled={busy || undefined}
                  tabIndex={busy ? -1 : undefined}
                  onClick={(event) => {
                    if (busy) event.preventDefault();
                  }}
                >
                  <Icon size={18} />
                  <span>{title}</span>
                </Link>
              ),
            )}
          </nav>
          <div className="selected-location">
            <span>SELECTED AREA</span>
            <strong>{hasSelectedLocation ? place : "No area selected"}</strong>
            <p>
              {hasSelectedLocation
                ? `Analysed box: ${areaDescription.size}, centred ${areaDescription.near || `at ${areaDescription.centre}`}. Used across the satellite analysis modules.`
                : "Choose a location on the home screen or in an analysis page."}
            </p>
          </div>
        </aside>
        <main className="module-main">{children}</main>
      </div>
    </div>
  );
}
