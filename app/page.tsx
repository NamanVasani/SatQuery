import Link from "next/link";
import ExploreMap from "@/components/explore-map";
import PlacePicker from "@/components/place-picker";
export default function EarthHome() {
  return (
    <section className="module-page earth-home">
      <header className="page-heading">
        <p>YOUR PLANET. YOUR PERSPECTIVE.</p>
        <h1>Explore our Earth.</h1>
        <span>Choose a country, find a city, and zoom into the places that matter.</span>
      </header>
      <div className="explore-workspace">
        <ExploreMap />
        <aside className="module-card explorer-controls">
          <p className="panel-eyebrow">START WITH A PLACE</p>
          <h2>Where are we looking?</h2>
          <PlacePicker />
          <p className="module-note">
            Drag the Earth to rotate it. Select a country or search a place above.
          </p>
          <p className="module-note">
            At street zoom, open gold building outlines and pink hospitals to see their mapped
            details. Enable map details to use public street maps.
          </p>
          <Link className="module-link" href="/query">
            Ask about this area →
          </Link>
          <Link className="module-link" href="/analysis">
            Run satellite analysis →
          </Link>
          <Link className="module-link" href="/reports">
            View your latest report →
          </Link>
        </aside>
      </div>
    </section>
  );
}
