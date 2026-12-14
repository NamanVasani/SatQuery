"use client";
import PlacePicker from "@/components/place-picker";
import WatchPlaces from "@/components/watch-places";
import { useAuth } from "@/components/auth-provider";

export default function PlacesPage() {
  const { demo } = useAuth();
  return (
    <section className="module-page">
      <header className="page-heading">
        <p>Watch my places</p>
        <h1>My places</h1>
        <span>
          Save up to 5 places: a small area, a city or a state. Choose what to watch: greenness drop on crops, new
          flooding (radar sees through clouds) or night lights going dark (a possible power cut). SatQuery compares each
          new check with the last one and alerts you on the bell (top right) when a real change shows up.
        </span>
      </header>
      <div className="analysis-workspace">
        <PlacePicker map />
        <section className="module-card">
          {demo ? (
            <p className="module-note">Watching places needs a SatQuery account, so it is turned off in the demo.</p>
          ) : (
            <WatchPlaces />
          )}
        </section>
      </div>
    </section>
  );
}
