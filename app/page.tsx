import Link from "next/link";
import ExploreMap from "@/components/explore-map";
import PlacePicker from "@/components/place-picker";
export default function EarthHome() {
  return (
    <section className="module-page earth-home">
      <header className="page-heading">
        <p>Your planet. Your perspective.</p>
        <h1>Explore our Earth.</h1>
        <span>Choose a country, find a city, and zoom into the places that matter.</span>
      </header>
      <div className="explore-workspace">
        <ExploreMap />
        <aside className="module-card explorer-controls">
          <p className="panel-eyebrow">Start with a place</p>
          <h2>Where are we looking?</h2>
          <PlacePicker hint={false} />
          <ol className="explorer-steps">
            <li>Search a country, or click it on the Earth.</li>
            <li>Pick a state or city from the list.</li>
            <li>Zoom in and click the map to choose an area.</li>
          </ol>
          <Link className="module-link" href="/ask">
            Ask about this area →
          </Link>
          <Link className="module-link" href="/land">
            Run satellite analysis →
          </Link>
          <Link className="module-link" href="/reports">
            View your reports →
          </Link>
        </aside>
      </div>
    </section>
  );
}
