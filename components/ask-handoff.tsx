"use client";
// Ask SatQuery -> module page: the page takes the place, box and dates the question named, then runs itself.
import { useEffect, useRef, useState } from "react";
import { MessageSquareText } from "lucide-react";
import { subscribeHandoffs, takeHandoff } from "@/components/module-jobs";
import { useSatQuery } from "@/components/satquery-provider";
import { boxAround } from "@/components/box-picker";
import type { FieldBox } from "@/components/field-map";

export type AskPlace = {
  label: string;
  name: string;
  kind: string;
  center: [number, number];
  bbox: FieldBox;
  country: string;
  country_name: string;
  from_question: boolean;
};
export type AskPlan = {
  route: string;
  page: string;
  page_title: string;
  summary: string;
  place: AskPlace | null;
  index: "ndvi" | "ndwi" | "ndbi" | null;
  before_year: number | null;
  after_year: number | null;
  crop: string | null;
  notes: string[];
};
export type Asked = { question: string; plan: AskPlan; planMs: number };

const ASK = (page: string) => `ask:${page}`;

/** The box a page should check: the person's own small box, else a square of `metres` around the place. */
export function askBox(place: AskPlace | null, metres: number, maxDegrees: number): FieldBox | null {
  if (!place) return null;
  const [w, s, e, n] = place.bbox;
  if (!place.from_question && e - w <= maxDegrees && n - s <= maxDegrees) return place.bbox;
  return boxAround(place.center[1], place.center[0], metres);
}

/** Take a hand-off from Ask SatQuery for this page; `onAsk` runs after the place is applied. */
export function useAskHandoff(page: string, onAsk: (asked: Asked) => void): Asked | null {
  const { applyLocation } = useSatQuery();
  const callback = useRef(onAsk);
  useEffect(() => {
    callback.current = onAsk;
  });
  const [asked, setAsked] = useState<Asked | null>(null);
  useEffect(() => {
    const check = () => {
      const h = takeHandoff(ASK(page));
      if (!h) return;
      if (h.location) applyLocation(h.location as Record<string, unknown>);
      const next: Asked = { question: h.question, plan: h.plan as AskPlan, planMs: h.planMs };
      setAsked(next);
      callback.current(next);
    };
    queueMicrotask(check);
    return subscribeHandoffs(() => queueMicrotask(check));
  }, [page, applyLocation]);
  return asked;
}

/** "You asked …" card at the top of the page that answers it. */
export function AskedNote({ asked }: { asked: Asked | null }) {
  if (!asked) return null;
  return (
    <aside className="asked-note" aria-label="Your question">
      <MessageSquareText size={22} aria-hidden="true" />
      <div>
        <p>
          <b>You asked:</b> “{asked.question}”
        </p>
        <p>{asked.plan.summary}</p>
        {asked.plan.notes.map((note) => (
          <p key={note} className="asked-note-extra">
            {note}
          </p>
        ))}
      </div>
    </aside>
  );
}
