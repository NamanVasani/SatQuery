"use client";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { API_URL, SIGNED_OUT_EVENT, apiError, apiFetch, setCsrfToken } from "@/lib/api";
import { setLightServer } from "@/lib/ready";
import { setDemoReports } from "@/lib/reports";

export type User = { id: number; email: string; is_admin: boolean };
type AuthState = {
  user: User | null;
  demo: boolean;
  /** A small free server that shows saved real results for ready places only (lib/ready.ts). */
  light: boolean;
  /** Light server: the pages whose check runs live for any place. */
  live: readonly string[];
  checking: boolean;
  /** The API could not be reached at all (not the same as "signed out"). */
  offline: boolean;
  signIn: (mode: "login" | "signup", email: string, password: string, captcha?: string, remember?: boolean) => Promise<void>;
  signOut: () => Promise<void>;
  retry: () => void;
};

export const PUBLIC_PAGES = ["/login", "/signup"];
/** Open to everyone; signed-in users still see them inside the app. */
export const OPEN_PAGES: string[] = [];
const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [user, setUser] = useState<User | null>(null);
  const [demo, setDemo] = useState(false);
  const [light, setLight] = useState(false);
  const [live, setLive] = useState<readonly string[]>([]);
  const [checking, setChecking] = useState(true);
  const [offline, setOffline] = useState(false);
  const [attempt, setAttempt] = useState(0);

  const accept = useCallback((payload: { user: User | null; csrf_token: string; demo: boolean; light?: boolean; live?: string[] }) => {
    setCsrfToken(payload.csrf_token);
    setDemoReports(payload.demo);
    setDemo(payload.demo);
    setLightServer(Boolean(payload.light), payload.live);
    setLive(payload.live ?? []);
    setLight(Boolean(payload.light));
    setUser(payload.user);
  }, []);

  useEffect(() => {
    let active = true;
    apiFetch(`${API_URL}/api/auth/me`, { signal: AbortSignal.timeout(8_000) })
      .then(async (response) => {
        if (!active) return;
        setOffline(false);
        if (response.ok) accept(await response.json());
        // A busy or restarting server is not "signed out": keep the page and show the offline note.
        else if (response.status === 429 || response.status >= 500) setOffline(true);
        else setUser(null);
      })
      .catch(() => {
        if (active) setOffline(true);
      })
      .finally(() => {
        if (active) setChecking(false);
      });
    return () => {
      active = false;
    };
  }, [accept, attempt]);

  useEffect(() => {
    const signedOut = () => setUser(null);
    window.addEventListener(SIGNED_OUT_EVENT, signedOut);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, signedOut);
  }, []);

  const isPublic = PUBLIC_PAGES.includes(pathname);
  const isOpen = OPEN_PAGES.includes(pathname);
  useEffect(() => {
    if (checking || offline) return;
    if (!user && !isPublic && !isOpen) router.replace("/login");
    if (user && isPublic) router.replace("/");
  }, [checking, offline, user, isPublic, isOpen, router]);

  async function signIn(mode: "login" | "signup", email: string, password: string, captcha = "", remember = true) {
    const response = await apiFetch(`${API_URL}/api/auth/${mode}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      // remember: false asks for a sign-in that ends when the browser closes.
      body: JSON.stringify({ email, password, remember, ...(captcha ? { captcha } : {}) }),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) throw new Error(apiError(payload, mode === "login" ? "Sign-in failed." : "Sign-up failed."));
    accept(payload as { user: User; csrf_token: string; demo: boolean; light?: boolean; live?: string[] });
    router.replace("/");
  }

  async function signOut() {
    await apiFetch(`${API_URL}/api/auth/logout`, { method: "POST" }).catch(() => undefined);
    setCsrfToken("");
    setUser(null);
    router.replace("/login");
  }

  return (
    <AuthContext.Provider value={{ user, demo, light, live, checking, offline, signIn, signOut, retry: () => { setChecking(true); setOffline(false); setAttempt((n) => n + 1); } }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error("Auth provider is missing");
  return auth;
}
