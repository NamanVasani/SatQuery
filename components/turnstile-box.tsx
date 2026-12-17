"use client";
import { useEffect, useRef, useState } from "react";
import { API_URL, apiFetch } from "@/lib/api";

type TurnstileApi = {
  render: (element: HTMLElement, options: Record<string, unknown>) => string;
  reset: (id?: string) => void;
  remove: (id: string) => void;
};
declare global {
  interface Window {
    turnstile?: TurnstileApi;
  }
}

const SCRIPT_URL = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";

function loadScript(): Promise<void> {
  if (window.turnstile) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const existing = document.querySelector<HTMLScriptElement>(`script[src="${SCRIPT_URL}"]`);
    const script = existing ?? document.createElement("script");
    script.addEventListener("load", () => resolve());
    script.addEventListener("error", () => reject(new Error("captcha script")));
    if (!existing) {
      script.src = SCRIPT_URL;
      script.async = true;
      document.head.appendChild(script);
    }
  });
}

/**
 * Optional "I am human" check (Cloudflare Turnstile). Shows nothing unless the server
 * has the CAPTCHA switched on. `onToken("")` means "no token yet / expired".
 * `onRequired(true)` tells the form it must wait for a token before sending.
 */
export default function TurnstileBox({
  onToken,
  onRequired,
  resetKey,
}: {
  onToken: (token: string) => void;
  onRequired: (required: boolean) => void;
  resetKey: number;
}) {
  const box = useRef<HTMLDivElement>(null);
  const widget = useRef<string | null>(null);
  const [siteKey, setSiteKey] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    apiFetch(`${API_URL}/api/auth/captcha`)
      .then((response) => (response.ok ? (response.json() as Promise<{ site_key?: string | null }>) : null))
      .then((payload) => {
        if (!active) return;
        const key = typeof payload?.site_key === "string" && payload.site_key ? payload.site_key : null;
        setSiteKey(key);
        onRequired(Boolean(key));
      })
      .catch(() => active && onRequired(false));
    return () => {
      active = false;
    };
  }, [onRequired]);

  useEffect(() => {
    if (!siteKey || !box.current) return;
    let cancelled = false;
    loadScript()
      .then(() => {
        if (cancelled || !box.current || !window.turnstile) return;
        widget.current = window.turnstile.render(box.current, {
          sitekey: siteKey,
          callback: (token: string) => onToken(token),
          "expired-callback": () => onToken(""),
          "error-callback": () => onToken(""),
        });
      })
      .catch(() => !cancelled && setFailed(true));
    return () => {
      cancelled = true;
      if (widget.current && window.turnstile) window.turnstile.remove(widget.current);
      widget.current = null;
    };
  }, [siteKey, onToken]);

  useEffect(() => {
    if (resetKey > 0 && widget.current && window.turnstile) {
      window.turnstile.reset(widget.current);
      onToken("");
    }
  }, [resetKey, onToken]);

  if (!siteKey) return null;
  return (
    <div className="captcha-box">
      <div ref={box} />
      {failed && <p className="module-note">The &quot;I am human&quot; check could not load. Check your connection and refresh the page.</p>}
    </div>
  );
}
