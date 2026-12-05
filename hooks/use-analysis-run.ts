"use client";
// One analysis at a time: cancellation, a 5-minute deadline and timeout-aware fetch.
import { useEffect, useRef, useState } from "react";

const RUN_DEADLINE_MS = 300_000;

export function useAnalysisRun(onFailure: (message: string) => void, onSettled: () => void) {
  const activeRun = useRef<AbortController | null>(null);
  const [runStartedAt, setRunStartedAt] = useState<string | null>(null);

  useEffect(() => () => activeRun.current?.abort(), []);

  /** fetch() bound to the active run, with a friendlier timeout message. */
  async function request(url: string, init: RequestInit, timeout = 130_000) {
    const controller = activeRun.current;
    try {
      return await fetch(url, {
        ...init,
        signal: AbortSignal.any([...(controller ? [controller.signal] : []), AbortSignal.timeout(timeout)]),
      });
    } catch (cause) {
      if (controller?.signal.aborted) throw controller.signal.reason;
      if (cause instanceof DOMException && cause.name === "TimeoutError")
        throw new Error("The provider request timed out. Retry with a smaller area or shorter window.");
      throw cause;
    }
  }

  function failureMessage(cause: unknown, fallback: string): string {
    const reason = activeRun.current?.signal.aborted ? activeRun.current.signal.reason : cause;
    return reason instanceof Error ? reason.message : fallback;
  }

  async function execute(work: () => Promise<void>, onStart: () => void) {
    // A ref closes the gap before React renders disabled buttons.
    if (activeRun.current) return;
    const controller = new AbortController();
    activeRun.current = controller;
    setRunStartedAt(new Date().toISOString());
    onStart();
    const deadline = window.setTimeout(
      () => controller.abort(new Error("Analysis timed out. Retry with a smaller area or shorter window.")),
      RUN_DEADLINE_MS,
    );
    try {
      await work();
    } catch (cause) {
      onFailure(failureMessage(cause, "Analysis failed. Retry the request."));
    } finally {
      window.clearTimeout(deadline);
      controller.abort();
      if (activeRun.current === controller) activeRun.current = null;
      onSettled();
    }
  }

  return {
    request,
    failureMessage,
    execute,
    isRunning: () => activeRun.current !== null,
    cancelRun: () => activeRun.current?.abort(new Error("Analysis cancelled. You can start another run.")),
    runStartedAt,
    setRunStartedAt,
  };
}
