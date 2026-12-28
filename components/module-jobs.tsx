"use client";
// Shared, page-independent state for running several modules at once:
//  - pop-ups ("Output of <module> came") that show on whatever page is open
//  - each module page's own workspace, so the top bar can show the open page's run
//  - AI Query hand-off: the plan goes to the matching module page, which runs it there
import Link from "next/link";
import { useSyncExternalStore } from "react";
import { X } from "lucide-react";
import { isCalmRefusal } from "@/lib/ready";
import { keyTitle, pageKey, urlForKey } from "@/lib/routes";

function store<T>(initial: T) {
  let value = initial;
  const subs = new Set<() => void>();
  const get = () => value;
  const set = (next: T) => {
    value = next;
    subs.forEach((fn) => fn());
  };
  const subscribe = (fn: () => void) => {
    subs.add(fn);
    return () => {
      subs.delete(fn);
    };
  };
  return { get, set, subscribe };
}

// ---------- pop-ups ----------
type Note = { id: number; title: string; text: string; href: string; ok: boolean; here?: boolean };
const notes = store<Note[]>([]);
let noteSeq = 0;

export function moduleTitle(path: string) {
  return keyTitle(path) ?? "SatQuery";
}

export function notifyOutput(path: string, ok = true, detail = "") {
  if (typeof window === "undefined") return;
  const name = moduleTitle(path);
  const note: Note = {
    id: ++noteSeq,
    href: urlForKey(path),
    ok,
    title: ok ? `Output of ${name} came` : `${name} could not finish`,
    text: detail || (ok ? "Your result is ready." : "Open the module to see why, then try again."),
  };
  const here = pageKey(window.location.pathname) === path;
  // Already on that page: the result is on screen, so no pop-up (it could cover the picture).
  // The same for a light server's "not here" or "busy": the page itself says it calmly.
  if (here && (ok || isCalmRefusal(detail))) return;
  notes.set([...notes.get(), { ...note, here }].slice(-4));
  // On another page it stays a full minute (Naman may be busy elsewhere); "Close" removes it sooner.
  window.setTimeout(() => dismissNote(note.id), here ? 5_000 : 60_000);
}

function dismissNote(id: number) {
  notes.set(notes.get().filter((n) => n.id !== id));
}

export function OutputToasts() {
  const list = useSyncExternalStore(notes.subscribe, notes.get, notes.get);
  if (!list.length) return null;
  return (
    <output className="output-toasts" aria-live="polite">
      {list.map((n) => (
        <div key={n.id} className={`output-toast ${n.ok ? "is-ok" : "is-bad"}`}>
          <div className="output-toast-text">
            <strong>{n.title}</strong>
            <span>{n.text}</span>
          </div>
          {!n.here && (
            <Link href={n.href} className="output-toast-open" onClick={() => dismissNote(n.id)}>
              Open
            </Link>
          )}
          <button type="button" className="output-toast-close" aria-label="Close" onClick={() => dismissNote(n.id)}>
            <X size={16} aria-hidden="true" />
          </button>
        </div>
      ))}
    </output>
  );
}

// ---------- each page's workspace (read by the top bar) ----------
const spaces = store<Record<string, unknown>>({});
export function publishWorkspace(path: string, value: unknown) {
  if (spaces.get()[path] === value) return;
  spaces.set({ ...spaces.get(), [path]: value });
}
export function dropWorkspace(path: string) {
  const { [path]: _gone, ...rest } = spaces.get();
  void _gone;
  spaces.set(rest);
}
export function useWorkspaceAt<T>(path: string): T | undefined {
  return useSyncExternalStore(
    spaces.subscribe,
    () => spaces.get()[path] as T | undefined,
    () => undefined,
  );
}

// ---------- AI Query hand-off ----------
export type Handoff = { plan: unknown; location: unknown; question: string; planMs: number };
const handoffs = store<Record<string, Handoff>>({});
export function handOff(path: string, h: Handoff) {
  handoffs.set({ ...handoffs.get(), [path]: h });
}
export function takeHandoff(path: string): Handoff | undefined {
  const h = handoffs.get()[path];
  if (h) {
    const { [path]: _taken, ...rest } = handoffs.get();
    void _taken;
    handoffs.set(rest);
  }
  return h;
}
export function hasHandoff(path: string) {
  return Boolean(handoffs.get()[path]);
}
export const subscribeHandoffs = handoffs.subscribe;
