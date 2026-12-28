"use client";
// What is happening while a satellite run is busy: real milestones (ticked only when they really
// arrive), the time so far and an honest usual range for a box this size.
import { useEffect, useState } from "react";
import { Check } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { pictureWords } from "@/lib/ready";
import { useWaitingLine } from "@/lib/long-run";
import { useSatQuery } from "@/components/satquery-provider";
import { estimateSeconds, formatEstimate, type ProgressMode } from "@/lib/run-progress";

export type Step = { label: string; done: boolean };

/** `steps` / `box`: pages that do not use the shared workspace (Floods) pass their own milestones and box. */
/** `sizeWord`: what the usual time depends on (default "for a box this size"). */
export default function RunProgress({ mode, steps: ownSteps, box, sizeWord = "for a box this size" }: { mode: ProgressMode; steps?: Step[]; box?: [number, number, number, number] | null; sizeWord?: string }) {
  const { bbox: sharedBox, previews, landcoverReference } = useSatQuery();
  const bbox = box ?? sharedBox;
  const [started] = useState(() => Date.now());
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => setSeconds(Math.round((Date.now() - started) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, [started]);
  // The light server is a small machine: measured there, the same checks take about three times as long.
  const { light } = useAuth();
  const waiting = useWaitingLine();
  const usual = estimateSeconds(mode, bbox as [number, number, number, number]).map((s) => s * (light ? 3 : 1)) as [number, number];
  const [, high] = usual;
  const steps: Step[] = ownSteps ??
    (mode === "change"
      ? [
          { label: "Find a clear picture of the earlier year", done: Boolean(previews.before) },
          { label: "Find a clear picture of the later year", done: Boolean(previews.after) },
          { label: "Measure what changed, pixel by pixel", done: false },
          { label: "Make the Full HD before and after pictures", done: false },
        ]
      : mode === "landcover"
        ? [
            { label: "Find the latest clear satellite picture", done: Boolean(previews.image) },
            { label: "Read the official ESA land map (2021)", done: Boolean(landcoverReference) },
            { label: "Download six colour bands and sort every spot into 4 land types", done: false },
            { label: "Draw the Full HD land-type map", done: false },
          ]
        : [
            { label: "Find a clear satellite picture", done: Boolean(previews.image) },
            { label: "Measure the signal in every clear pixel", done: false },
            { label: "Make the Full HD pictures", done: false },
          ]);
  const current = steps.findIndex((step) => !step.done);
  return (
    <div className="run-progress" aria-live="polite">
      <p className="run-progress-title">{waiting || "Working on it…"} {seconds} s</p>
      <span className="run-progress-estimate">
        Usually {formatEstimate(usual)} {sizeWord}{" "}
        (repeat runs are faster).
      </span>
      <ol className="run-progress-steps">
        {steps.map((step, index) => (
          <li key={step.label} data-state={step.done ? "done" : index === current ? "now" : "next"}>
            <i aria-hidden="true">{step.done ? <Check size={16} /> : index + 1}</i>
            {pictureWords(step.label)}
            {step.done ? <span className="sr-only"> (done)</span> : index === current ? <span className="sr-only"> (now)</span> : null}
          </li>
        ))}
      </ol>
      {seconds > high && (
        <span className="run-progress-slow">
          Taking longer than usual: {light ? "another person’s check may be running first, or " : ""}the free satellite archive is slow right now. You can open other tabs; this
          result keeps running and waits here.
        </span>
      )}
    </div>
  );
}
