"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { AlertTriangle, Home, Info, LogOut, Menu, Satellite, ShieldCheck, X } from "lucide-react";
import ThemeSwitch from "@/components/theme-switch";
import { useEffect, useState, type ReactNode } from "react";
import { API_URL, apiFetch } from "@/lib/api";
import { MODULES } from "@/lib/modules";
import { useOpenPageWorkspace } from "@/components/satquery-provider";
import { useAuth } from "@/components/auth-provider";
import NotificationsBell from "@/components/notifications-bell";

export default function ModuleShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  // The open page's own workspace (other pages may be running in the background).
  const open = useOpenPageWorkspace();
  const status = open?.status ?? "ready";
  const place = open?.place ?? "";
  const hasSelectedLocation = open?.hasSelectedLocation ?? false;
  const cancelRun = open?.cancelRun ?? (() => undefined);
  const areaDescription = open?.areaDescription ?? { size: "", centre: "", near: "", label: "", summary: "" };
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
  if (menuPath !== pathname) {
    setMenuPath(pathname);
    setMenuOpen(false);
  }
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
  return (
    <div className="modules-app">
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
        <output className="workspace-status">
          {busy && (
            <>
              Analysis in progress
              <button type="button" onClick={cancelRun}>Cancel analysis</button>
            </>
          )}
        </output>
        <div className="header-tools">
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
            <NotificationsBell />
            <span title={user.email}>{user.email}</span>
            <button type="button" onClick={() => void signOut()} disabled={busy}>
              <LogOut size={16} /> Sign out
            </button>
          </div>
        )}
        </div>
      </header>
      {serviceProblem && (
        <div className={`service-banner${serviceWarningOnly ? " service-banner-info" : ""}`} role={serviceWarningOnly ? "status" : "alert"}>
          <details>
            <summary>
              {serviceWarningOnly ? <Info size={18} aria-hidden="true" /> : <AlertTriangle size={18} aria-hidden="true" />}
              <span>
                {backupProvider ? (
                  <><b>Running on the backup satellite source: analyses work normally.</b> Pictures come from {backupProvider} (the same free Copernicus Sentinel data).</>
                ) : serviceWarningOnly ? (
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
        <aside id="module-sidebar" className="module-sidebar" data-open={menuOpen || undefined}>
          <div className="selected-location">
            <span>Selected area</span>
            <strong>{hasSelectedLocation ? place : "No area selected"}</strong>
            <p>
              {hasSelectedLocation
                ? `Analysed box: ${areaDescription.size}, centred ${areaDescription.near || `at ${areaDescription.centre}`}. Used on this page only: each tool remembers its own place.`
                : "This page has no place yet. Choose a country and place on this page."}
            </p>
          </div>
          <p className="nav-caption">Analysis tools</p>
          <nav className="module-nav" aria-label="Project modules">
            {[
              { href: "/", title: "Home", icon: Home },
              ...MODULES,
              ...(user?.is_admin && !demoMode ? [{ href: "/admin", title: "Admin", icon: ShieldCheck }] : []),
            ].map(
              ({ href, title, icon: Icon }) => (
                <Link
                  key={href}
                  href={href}
                  aria-current={pathname === href ? "page" : undefined}
                  // Never locked: a running module keeps working in the background while you open others.
                >
                  <Icon size={20} />
                  <span>{title}</span>
                </Link>
              ),
            )}
          </nav>
          <div className="sidebar-theme">
            <ThemeSwitch userId={user?.id} />
          </div>
        </aside>
        <main className="module-main">{children}</main>
      </div>
    </div>
  );
}
