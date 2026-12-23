"use client";
import { AreaPrompt } from "@/components/area-prompt";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { AlertTriangle, Home, Info, LogOut, Menu, Satellite, ShieldCheck, X } from "lucide-react";
import ThemeSwitch from "@/components/theme-switch";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { API_URL, apiFetch } from "@/lib/api";
import { ACCOUNT_PAGES, MODULES } from "@/lib/modules";
import { SECTIONS, findTab, tabUrl } from "@/lib/routes";
import { useOpenPageWorkspace } from "@/components/satquery-provider";
import { useAuth } from "@/components/auth-provider";
import { BELL_OPENED } from "@/components/notifications-bell";

/** Sidebar groups: each module with its tabs listed under it (owner's Home picture, 23 Dec). */
const NAV_GROUPS = [
  { title: "Floods", bases: ["/floods"] },
  { title: "Farms & crops", bases: ["/farms"] },
  { title: "Land & change", bases: ["/land"] },
  { title: "Night lights & cities", bases: ["/night-lights", "/city-report"] },
].map((group) => ({ title: group.title, sections: SECTIONS.filter((section) => group.bases.includes(section.base)) }));

export default function ModuleShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  // The open page's own workspace (other pages may be running in the background).
  const open = useOpenPageWorkspace();
  const status = open?.status ?? "ready";
  const cancelRun = open?.cancelRun ?? (() => undefined);
  const busy = status === "searching";
  const { user, demo: demoMode, signOut } = useAuth();
  // Tell people up front when the Copernicus key is broken, instead of failing every analysis.
  const [serviceProblem, setServiceProblem] = useState("");
  const [serviceWarningOnly, setServiceWarningOnly] = useState(false);
  const [backupProvider, setBackupProvider] = useState("");
  const signedIn = Boolean(user);
  // Phone: the sidebar becomes a menu opened from the header.
  const [menuOpen, setMenuOpen] = useState(false);
  const [menuPath, setMenuPath] = useState(pathname);
  // Backup-source chip popover: closes on outside click, Escape, page change and when the alerts open.
  const [chipOpen, setChipOpen] = useState(false);
  const chipRef = useRef<HTMLDetailsElement>(null);
  if (menuPath !== pathname) {
    setMenuPath(pathname);
    setMenuOpen(false);
    setChipOpen(false);
  }
  useEffect(() => {
    if (!chipOpen && !menuOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setChipOpen(false);
      setMenuOpen(false);
    };
    const onDown = (event: PointerEvent) => {
      if (chipOpen && !chipRef.current?.contains(event.target as Node)) setChipOpen(false);
    };
    const onBell = () => setChipOpen(false);
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onDown);
    window.addEventListener(BELL_OPENED, onBell);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onDown);
      window.removeEventListener(BELL_OPENED, onBell);
    };
  }, [chipOpen, menuOpen]);
  useEffect(() => {
    // Only once signed in: before that the API answers "Please sign in" (a console error for nothing).
    if (!signedIn) return;
    let active = true;
    apiFetch(`${API_URL}/api/satellite/status`)
      .then((response) => (response.ok ? (response.json() as Promise<{ ok?: boolean; message?: unknown; warning?: unknown; backup_active?: boolean; backup_provider?: string }>) : null))
      .then((body) => {
        if (!active || !body) return;
        if (body.ok === false && typeof body.message === "string") {
          // Copernicus is out but the backup provider keeps analyses working: a notice, not an error.
          setServiceWarningOnly(Boolean(body.backup_active));
          setBackupProvider(body.backup_active && typeof body.backup_provider === "string" ? body.backup_provider : "");
          setServiceProblem(body.message);
        }
        else if (typeof body.warning === "string") {
          setServiceWarningOnly(true);
          setServiceProblem(body.warning);
        }
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [signedIn]);
  // Never locked: a running module keeps working in the background while you open others.
  const navLink = ({ href, title, icon: Icon }: { href: string; title: string; icon: typeof Home }) => (
    <Link
      key={href}
      href={href}
      aria-current={pathname === href || findTab(pathname)?.section.base === href ? "page" : undefined}
    >
      <Icon size={20} />
      <span>{title}</span>
    </Link>
  );
  return (
    <div className="modules-app" data-backdrop={pathname.startsWith("/night-lights") ? "night" : "day"}>
      <header className="topbar">
        <Link
          className="brand-lockup"
          href="/"
          aria-label="SatQuery home"
        >
          <div className="brand-mark">
            <Satellite size={21} />
          </div>
          <div>
            <strong>SatQuery</strong>
            <span>AI</span>
          </div>
        </Link>
        <div id="topbar-tabs" className="topbar-tabs" />
        <output className="workspace-status">
          {busy && (
            <>
              Analysis in progress
              <button type="button" onClick={cancelRun}>Cancel analysis</button>
            </>
          )}
        </output>
        <div className="header-tools">
        {backupProvider && (
          // Analyses work normally on the backup source, so this is a small status chip, not a page banner.
          <details
            className="backup-chip"
            ref={chipRef}
            open={chipOpen}
            onToggle={(event) => setChipOpen(event.currentTarget.open)}
          >
            <summary title="Backup satellite source in use">
              <Info size={16} aria-hidden="true" />
              <span className="backup-chip-text">Backup source</span>
              <span className="sr-only">Backup satellite source in use: analyses work normally</span>
            </summary>
            <p>
              The main satellite service is not available right now, so the same Sentinel pictures come from a
              backup source. Analyses work normally; some pictures may load a little slower.
            </p>
          </details>
        )}
        <ThemeSwitch userId={user?.id} />
        <button
          type="button"
          className="menu-toggle"
          aria-expanded={menuOpen}
          aria-controls="module-sidebar"
          onClick={() => setMenuOpen((open) => !open)}
        >
          {menuOpen ? <X size={20} aria-hidden="true" /> : <Menu size={20} aria-hidden="true" />}
          <span className="sr-only">Menu</span>
        </button>
        {user && !demoMode && (
          <div className="account-menu">
            <span title={user.email}>{user.email}</span>
            <button type="button" onClick={() => void signOut()} disabled={busy}>
              <LogOut size={16} /> Sign out
            </button>
          </div>
        )}
        </div>
      </header>
      {serviceProblem && !backupProvider && (
        <div className={`service-banner${serviceWarningOnly ? " service-banner-info" : ""}`} role={serviceWarningOnly ? "status" : "alert"}>
          <details>
            <summary>
              {serviceWarningOnly ? <Info size={18} aria-hidden="true" /> : <AlertTriangle size={18} aria-hidden="true" />}
              <span>
                {serviceWarningOnly ? (
                  <><b>Satellite key reminder.</b> Everything works today.</>
                ) : (
                  <><b>Satellite analyses are paused.</b> Saved reports, uploads and the map still work.</>
                )}
              </span>
              <span className="service-banner-toggle">Details</span>
            </summary>
            <p>{serviceProblem}</p>
          </details>
        </div>
      )}
      {demoMode && (
        <output className="demo-banner">
          <b>Demo mode</b> · No sign-in needed. Results are a saved real satellite run for central
          Ahmedabad, shown whatever area you pick. Reports are kept only in this browser tab.
        </output>
      )}
      <div className="module-shell">
        {menuOpen && (
          <button type="button" className="menu-backdrop" aria-label="Close menu" onClick={() => setMenuOpen(false)} />
        )}
        <aside id="module-sidebar" className="module-sidebar" data-open={menuOpen || undefined}>
          {user && !demoMode && (
            <p className="sidebar-account" title={user.email}>
              Signed in as <b>{user.email}</b>
            </p>
          )}
          <nav className="module-nav" aria-label="Home">
            {navLink({ href: "/", title: "Home", icon: Home })}
          </nav>
          {NAV_GROUPS.map((group) => (
            <div className="nav-group" key={group.title}>
              <p className="nav-caption">{group.title}</p>
              <nav className="module-nav module-nav-tabs" aria-label={group.title}>
                {group.sections.flatMap((section) => {
                  const Icon = MODULES.find((m) => m.href === section.base)?.icon ?? Home;
                  return section.tabs.map((tab, index) => {
                    const href = tabUrl(section, tab);
                    return (
                      <Link
                        key={href}
                        href={href}
                        aria-current={findTab(pathname)?.tab.key === tab.key ? "page" : undefined}
                        data-sub={index > 0 || undefined}
                      >
                        {index === 0 ? <Icon size={20} aria-hidden="true" /> : <span className="nav-icon-space" aria-hidden="true" />}
                        <span>{section.tabs.length > 1 ? tab.label : section.title}</span>
                      </Link>
                    );
                  });
                })}
              </nav>
            </div>
          ))}
          <p className="nav-caption nav-caption-account">Your work</p>
          <nav className="module-nav" aria-label="Your work">
            {[
              ...ACCOUNT_PAGES,
              ...(user?.is_admin && !demoMode ? [{ href: "/admin", title: "Admin", icon: ShieldCheck }] : []),
            ].map(navLink)}
          </nav>
          {backupProvider && (
            <p className="sidebar-backup-note">
              <Info size={16} aria-hidden="true" /> Backup satellite source in use: analyses work normally.
            </p>
          )}
          <div className="sidebar-theme">
            <ThemeSwitch userId={user?.id} />
          </div>
        </aside>
        <main className="module-main">
          {children}
          <p className="image-credit">
            Background pictures: NASA Visible Earth, Blue Marble (land surface) and Earth&apos;s City Lights (DMSP),
            public domain.
          </p>
        </main>
        <AreaPrompt />
      </div>
    </div>
  );
}
