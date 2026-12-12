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
          Save up to 5 small areas. SatQuery looks for a new clear Sentinel-2 image every day and only measures the
          place when one exists, then alerts you (bell, top right) when water, vegetation or built-up surfaces change.
        </span>
      </header>
      <div className="analysis-workspace">
        <section className="module-card analysis-controls">
          <h2>Choose an area</h2>
          <PlacePicker map />
        </section>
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
