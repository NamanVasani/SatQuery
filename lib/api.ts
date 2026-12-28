import { isLongRun, longRun } from "./long-run.ts";
import { plainError } from "./plain-text.ts";
// One place for talking to the SatQuery API: the base URL, the sign-in cookie
// (sent with every request) and the CSRF token the API wants on every write.

function defaultApiUrl() {
  const configured = process.env.NEXT_PUBLIC_API_URL;
  if (configured !== undefined) return configured;
  // Same host name as the page (localhost or 127.0.0.1), so the sign-in cookie
  // counts as same-site; the API listens on port 8004.
  if (typeof window !== "undefined") return `${window.location.protocol}//${window.location.hostname}:8004`;
  return "http://127.0.0.1:8004";
}

export const API_URL = defaultApiUrl().replace(/\/$/, "");
export const SIGNED_OUT_EVENT = "satquery:signed-out";

export const UNREACHABLE = "SatQuery could not be reached. Check your internet connection and try again in a minute.";

let csrfToken = "";
export function setCsrfToken(token: string) {
  csrfToken = token;
}

export async function apiFetch(url: string, init: RequestInit = {}) {
  return isLongRun(url, (init.method ?? "GET").toUpperCase()) ? longRun(url, init, send) : send(url, init);
}

async function send(url: string, init: RequestInit) {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (method !== "GET" && method !== "HEAD" && csrfToken) headers.set("X-CSRF-Token", csrfToken);
  let response: Response;
  try {
    response = await fetch(url, { ...init, headers, credentials: "include" });
  } catch (problem) {
    // The browser only says "Failed to fetch" / "Load failed"; a cancelled or timed-out call keeps its own reason.
    if (problem instanceof TypeError) throw new Error(UNREACHABLE, { cause: problem });
    throw problem;
  }
  if (response.status === 401 && typeof window !== "undefined" && !url.includes("/api/auth/"))
    window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
  return response;
}

export function apiError(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== "object" || !("detail" in payload)) return fallback;
  if (typeof payload.detail === "string") return plainError(payload.detail);
  if (Array.isArray(payload.detail))
    return (
      payload.detail
        .map((item) => (typeof item?.msg === "string" ? plainError(item.msg.replace(/^Value error, /, "")) : fallback))
        .join("; ") || fallback
    );
  return fallback;
}
