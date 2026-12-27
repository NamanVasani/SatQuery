"use client";
// "Ready places": the light server's saved real results, one button each (lib/ready.ts). Not drawn on the full version.
import { Fragment, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { MapPin } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { hasHandoff, subscribeHandoffs, takeHandoff } from "@/components/module-jobs";
import { useSatQuery } from "@/components/satquery-provider";
import { isLightServer, readyNote, readyPlaces, type ReadyPlace } from "@/lib/ready";
import "@/app/ready-places.css";

/** Where Home leaves a ready place for the page that shows it. */
export const readyHandoff = (page: string) => `ready:${page}`;

export default function ReadyPlaces({ page, busy, onPick }: { page: string; busy: boolean; onPick: (place: ReadyPlace) => void }) {
  const { light } = useAuth();
  const { applyReady, placesLoading } = useSatQuery();
  const [places, setPlaces] = useState<ReadyPlace[] | null>(null);
  const [picked, setPicked] = useState("");
  useEffect(() => {
    if (!light) return;
    let active = true;
    void readyPlaces().then((all) => {
      if (active) setPlaces(all.filter((place) => place.page === page));
    });
    return () => {
      active = false;
    };
  }, [light, page]);
  // The country outlines (about 2 MB) must be there first, or the map could not show the place.
  const ready = Boolean(places) && !placesLoading;
  const pick = useCallback(
    (place: ReadyPlace) => {
      setPicked(place.id);
      applyReady(place);
      onPick(place);
    },
    [applyReady, onPick],
  );
  const pickRef = useRef(pick);
  useEffect(() => {
    pickRef.current = pick;
  });
  // A question asked on Home that one of these places answers.
  useEffect(() => {
    if (!ready) return;
    const check = () => {
      if (!hasHandoff(readyHandoff(page))) return;
      const place = takeHandoff(readyHandoff(page))?.plan as ReadyPlace | undefined;
      if (place) pickRef.current(place);
    };
    queueMicrotask(check);
    return subscribeHandoffs(() => queueMicrotask(check));
  }, [ready, page]);
  if (!light) return null;
  return (
    <section className="module-card ready-places" aria-labelledby={`ready-title-${page.slice(1)}`}>
      <h2 id={`ready-title-${page.slice(1)}`}>Ready places</h2>
      {places && places.length === 0 ? (
        <p className="module-note">The ready places could not be loaded. Refresh the page to try again.</p>
      ) : (
        <div className="ready-places-row">
          {(places ?? []).map((place) => (
            <button
              key={place.id}
              type="button"
              className="ready-place"
              aria-pressed={picked === place.id}
              disabled={busy || !ready}
              onClick={() => pick(place)}
            >
              <MapPin size={20} aria-hidden="true" />
              <span>
                <b>{place.name === place.country ? place.name : `${place.name}, ${place.country}`}</b>
                <span>{place.about}</span>
              </span>
            </button>
          ))}
        </div>
      )}
      {places !== null && places.length > 0 && (
        <p className="ready-places-note">{readyNote((places.find((place) => place.id === picked) ?? places[0]).recorded_on)}</p>
      )}
    </section>
  );
}

/** An extra check under a page. The light server shows it only for a ready place that has a saved answer for it. */
export function ReadyOnly({ has, children }: { has: "both" | "scene_questions"; children: ReactNode }) {
  const { readyPlace } = useSatQuery();
  if (!isLightServer()) return children;
  return readyPlace?.[has] ? <Fragment key={readyPlace.id}>{children}</Fragment> : null;
}
