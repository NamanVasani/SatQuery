"use client";
import { Moon, Sun } from "lucide-react";
import { useEffect, useSyncExternalStore } from "react";

export type Theme = "terra" | "graphite";
const GLOBAL_KEY = "satquery-theme";
const userKey = (userId?: string | number | null) => (userId == null ? "" : `${GLOBAL_KEY}:${userId}`);

function readTheme(userId?: string | number | null): Theme {
  try {
    const saved = (userKey(userId) && window.localStorage.getItem(userKey(userId))) || window.localStorage.getItem(GLOBAL_KEY);
    return saved === "graphite" ? "graphite" : "terra";
  } catch {
    return "terra";
  }
}

const THEME_EVENT = "satquery:theme";
function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.colorScheme = theme === "graphite" ? "dark" : "light";
  window.dispatchEvent(new Event(THEME_EVENT));
}
function subscribe(onChange: () => void) {
  window.addEventListener(THEME_EVENT, onChange);
  return () => window.removeEventListener(THEME_EVENT, onChange);
}
const currentTheme = (): Theme => (document.documentElement.dataset.theme === "graphite" ? "graphite" : "terra");

/** Terra Field (default) or Graphite Amber, saved per user in this browser. */
export default function ThemeSwitch({ userId }: { userId?: string | number | null }) {
  const theme = useSyncExternalStore(subscribe, currentTheme, () => "terra" as Theme);
  // Each signed-in user gets the theme they picked last time.
  useEffect(() => {
    applyTheme(readTheme(userId));
  }, [userId]);
  const next: Theme = theme === "terra" ? "graphite" : "terra";
  return (
    <button
      type="button"
      className="theme-switch"
      aria-label={`Switch to ${next === "graphite" ? "Graphite Amber (dark)" : "Terra Field (light)"} theme`}
      title={next === "graphite" ? "Graphite Amber theme" : "Terra Field theme"}
      onClick={() => {
        applyTheme(next);
        try {
          window.localStorage.setItem(GLOBAL_KEY, next);
          if (userKey(userId)) window.localStorage.setItem(userKey(userId), next);
        } catch {
          /* private mode: theme still changes for this visit */
        }
      }}
    >
      {theme === "terra" ? <Moon size={18} aria-hidden="true" /> : <Sun size={18} aria-hidden="true" />}
      <span>{theme === "terra" ? "Dark" : "Light"}</span>
    </button>
  );
}

/** Runs before the page paints so there is no flash of the wrong theme. */
export const THEME_BOOT_SCRIPT = `try{var t=localStorage.getItem("${GLOBAL_KEY}");document.documentElement.dataset.theme=t==="graphite"?"graphite":"terra";document.documentElement.style.colorScheme=t==="graphite"?"dark":"light"}catch(e){document.documentElement.dataset.theme="terra"}`;
