"use client";
// "Ready places": the light server's saved real results, one button each (lib/ready.ts), as shortcuts above
// the normal search, and what its pages say about live checks there. Nothing here is drawn on the full version.
import { useCallback, useEffect, useRef, useState } from "react";
import { Info, MapPin } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { hasHandoff, subscribeHandoffs, takeHandoff } from "@/components/module-jobs";
import { useSatQuery } from "@/components/satquery-provider";
import { coarserLine, isCalmRefusal, readyNote, readyPlaces, type ReadyPlace } from "@/lib/ready";
import "@/app/ready-places.css";

/** Where Home leaves a ready place for the page that shows it. */
export const readyHandoff = (page: string) => `ready:${page}`;

/** Measured on the free server (Dec 2026), for the usual square sizes. */
const LIVE_TIMES: Record<string, string> = {
};

function usePlaces(page: string) {
  const { light } = useAuth();
  const [places, setPlaces] = useState<ReadyPlace[] | null>(null);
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
  return places;
}

export default function ReadyPlaces({ page, busy, onPick }: { page: string; busy: boolean; onPick: (place: ReadyPlace) => void }) {
  const { light } = useAuth();
  const { applyReady, placesLoading } = useSatQuery();
  const places = usePlaces(page);
  const [picked, setPicked] = useState("");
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

/** Under a check's button on the light server: how long it takes there, and what it measures more coarsely. */
export function LiveNote({ page }: { page: string }) {
  const { light } = useAuth();
  if (!light) return null;
  return (
    <p className="module-note live-note">
      Live check, usually {LIVE_TIMES[page] ?? "one to three minutes"}. One check runs at a time on this free server. {coarserLine(page)}
    </p>
  );
}

/** Why a check gave no result. On the light server "not here" and "busy" are calm notes, not failures. */
export function RunError({ message, className = "api-error" }: { message: string; className?: string }) {
  if (!message) return null;
  if (isCalmRefusal(message))
    return (
      <output className="ready-only">
        <Info size={22} aria-hidden="true" />
        <p>{message}</p>
      </output>
    );
  return (
    <p className={className} role="alert">
      {message}
    </p>
  );
}
