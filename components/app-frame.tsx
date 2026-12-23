"use client";
import type { ReactNode } from "react";
import { usePathname } from "next/navigation";
import { Satellite } from "lucide-react";
import { OPEN_PAGES, PUBLIC_PAGES, useAuth } from "@/components/auth-provider";
import KeptPages from "@/components/kept-pages";
import { OutputToasts } from "@/components/module-jobs";
import ModuleShell from "@/components/module-shell";
import ThemeSwitch from "@/components/theme-switch";

function Centered({ children }: { children: ReactNode }) {
  return (
    <div className="auth-page">
      <div className="auth-theme"><ThemeSwitch /></div>
      <div className="brand-lockup auth-brand">
        <div className="brand-mark">
          <Satellite size={18} />
        </div>
        <div>
          <strong>SatQuery</strong>
          <span>AI</span>
        </div>
      </div>
      {children}
    </div>
  );
}

/** Sign-in gate: login/signup pages are open; every other page needs a signed-in user. */
export default function AppFrame({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { user, checking, offline, retry } = useAuth();
  if (PUBLIC_PAGES.includes(pathname)) return <main className="auth-full">{children}</main>;
  if (offline)
    return (
      <Centered>
        <section className="module-card auth-card" role="alert">
          <h1>SatQuery is not reachable</h1>
          <p className="module-note">The SatQuery server is not answering. Start it and try again.</p>
          <button className="run-button" type="button" onClick={retry}>
            Try again
          </button>
        </section>
      </Centered>
    );
  if (OPEN_PAGES.includes(pathname) && !checking && !user)
    return <main className="open-page">{children}</main>;
  if (checking || !user)
    return (
      <Centered>
        <p className="module-note" aria-live="polite">Loading…</p>
      </Centered>
    );
  // A new account starts with a clean workspace (no results from the last user).
  return (
    <div key={user.id} style={{ display: "contents" }}>
      <ModuleShell>
        <KeptPages>{children}</KeptPages>
      </ModuleShell>
      <OutputToasts />
    </div>
  );
}
