"use client";
// "Ready places": the light server's saved real results, one button each (lib/ready.ts), and what its pages show
// where a check cannot run there. Nothing here is drawn on the full version.
import { Fragment, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Info, MapPin } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { handOff, hasHandoff, subscribeHandoffs, takeHandoff } from "@/components/module-jobs";
import { useSatQuery } from "@/components/satquery-provider";
import { isCalmRefusal, isLightServer, readyNote, readyPlaces, type ReadyPlace } from "@/lib/ready";
import "@/app/ready-places.css";

/** Where Home leaves a ready place for the page that shows it. */
export const readyHandoff = (page: string) => `ready:${page}`;

/** Where Home leaves a question about a place that this page cannot check on the light server. */
export const notReadyHandoff = (page: string) => `not-ready:${page}`;

/** Light server: this page shows ready places only (its check does not run here). */
export function useReadyOnly(page: string) {
  const { light, live } = useAuth();
  return light && !live.includes(page);
}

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
  const { light, live } = useAuth();
  const { applyReady, placesLoading } = useSatQuery();
  const places = usePlaces(page);
  const [picked, setPicked] = useState("");
  // A question from Home about a place that cannot be checked here.
  const [unanswered, setUnanswered] = useState("");
  // The country outlines (about 2 MB) must be there first, or the map could not show the place.
  const ready = Boolean(places) && !placesLoading;
  const pick = useCallback(
    (place: ReadyPlace) => {
      setPicked(place.id);
      setUnanswered("");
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
      const other = takeHandoff(notReadyHandoff(page));
      if (other) {
        setPicked("");
        setUnanswered(other.question);
      }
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
      {unanswered && (
        <output className="ready-only">
          <Info size={22} aria-hidden="true" />
          <p>
            <b>You asked:</b> “{unanswered}” That needs the full version of SatQuery. These ready places show what the
            answer looks like, with saved real results:
          </p>
        </output>
      )}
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
        <p className="ready-places-note">{readyNote((places.find((place) => place.id === picked) ?? places[0]).recorded_on, live.includes(page))}</p>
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

/** The controls of a check. On a page with ready places only: a calm line and the same ready places instead. */
export function OwnPlaceCheck({ page, busy, children }: { page: string; busy: boolean; children: ReactNode }) {
  return useReadyOnly(page) ? <ReadyOnlyNote page={page} busy={busy} /> : children;
}

export function ReadyOnlyNote({ page, busy, reason = "Checking your own place needs the full version of SatQuery." }: { page: string; busy: boolean; reason?: string }) {
  const places = usePlaces(page);
  const { placesLoading } = useSatQuery();
  return (
    <div className="ready-only" role="note">
      <Info size={22} aria-hidden="true" />
      <div>
        <p>{reason} Here you can open a ready place and see its saved real result:</p>
        <div className="ready-only-row">
          {(places ?? []).map((place) => (
            <button
              key={place.id}
              type="button"
              className="secondary-button"
              disabled={busy || placesLoading}
              onClick={() => handOff(readyHandoff(page), { plan: place, location: null, question: "", planMs: 0 })}
            >
              {place.name}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

/** Light server: how long a live check takes there. */
export function LiveNote({ children }: { children: ReactNode }) {
  const { light } = useAuth();
  return light ? <p className="module-note live-note">{children}</p> : null;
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
