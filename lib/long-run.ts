// The light server's satellite checks take up to a few minutes there. No request stays open for that long: the check
// starts, this file asks how it is going, and the finished answer is collected. Callers see one normal answer.
// The full version never uses this file (lib/ready.ts switches it on).
import { useSyncExternalStore } from "react";

type Send = (url: string, init: RequestInit) => Promise<Response>;
const HEAVY =
  /\/api\/(analysis\/(change|farm-health|flood-check|landcover|optical-sar|question|sar|scene-question)|satellite\/(sar-)?image|crop-map\/area|crop-atlas\/analyse|flood-risk\/area|nightlights\/(analyze|country)|cityreport\/(build|pdf)|infrastructure\/history)$/;
const ASK_EVERY = 1500;
const LOST_AFTER = 8; // answers missed in a row before the page gives up

let on = false;
export function setLongRuns(value: boolean) {
  on = value;
}
export const isLongRun = (url: string, method: string) => on && method === "POST" && HEAVY.test(url.split("?")[0]);

// ---------- "2 other checks run first", shown by the progress box ----------
const waiting = new Map<string, string>();
const listeners = new Set<() => void>();
let line = "";
function say(run: string, message: string) {
  if (message) waiting.set(run, message);
  else waiting.delete(run);
  const next = waiting.values().next().value ?? "";
  if (next === line) return;
  line = next;
  listeners.forEach((tell) => tell());
}
const subscribe = (tell: () => void) => {
  listeners.add(tell);
  return () => {
    listeners.delete(tell);
  };
};
/** The place in the line of this visitor's own check, "" while it runs. */
export const useWaitingLine = () => useSyncExternalStore(subscribe, () => line, () => "");

function pause(milliseconds: number, signal?: AbortSignal | null) {
  return new Promise<void>((resolve, reject) => {
    if (signal?.aborted) return reject(signal.reason);
    const stop = () => {
      clearTimeout(timer);
      reject(signal!.reason);
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", stop);
      resolve();
    }, milliseconds);
    signal?.addEventListener("abort", stop, { once: true });
  });
}

/** Start the check, wait for it and return its answer. `send` is apiFetch's own request (cookie, sign-in, errors). */
export async function longRun(url: string, init: RequestInit, send: Send, every = ASK_EVERY): Promise<Response> {
  const run = crypto.randomUUID();
  const headers = new Headers(init.headers);
  headers.set("X-SatQuery-Run", run);
  headers.set("X-SatQuery-Later", "1");
  const started = await send(url, { ...init, headers });
  if (started.status !== 202) return started; // a saved result, or a plain "no" at once
  const state = `${url.slice(0, url.indexOf("/api/"))}/api/runs/${run}`;
  const signal = init.signal;
  let missed = 0;
  let quiet = every;
  try {
    for (;;) {
      await pause(quiet, signal);
      quiet = every;
      let reply: Response;
      try {
        reply = await send(state, { signal });
      } catch (problem) {
        if (signal?.aborted || ++missed >= LOST_AFTER) throw problem;
        quiet = every * 2;
        continue;
      }
      if (!reply.ok) {
        if (reply.status === 401 || ++missed >= LOST_AFTER) return reply;
        quiet = reply.status === 429 ? 15_000 : every * 2;
        continue;
      }
      missed = 0;
      const now = (await reply.json()) as { state: string; message?: string };
      if (now.state === "unknown") throw new Error("The free server started again during this check. Please run the check once more.");
      if (now.state === "finished") return await send(`${state}/result`, { signal });
      say(run, now.state === "waiting" ? (now.message ?? "") : "");
    }
  } catch (problem) {
    void send(state, { method: "DELETE", keepalive: true }).catch(() => undefined); // nobody waits for it any more
    throw problem;
  } finally {
    say(run, "");
  }
}
