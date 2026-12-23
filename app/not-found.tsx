import Link from "next/link";
import { Compass } from "lucide-react";

/** Friendly "page not found" inside the normal app frame (menu stays visible). */
export default function NotFound() {
  return (
    <section className="module-page not-found-page" aria-labelledby="not-found-title">
      <div className="module-card not-found-card">
        <Compass size={40} aria-hidden="true" />
        <p className="eyebrow">Page not found</p>
        <h1 id="not-found-title">We could not find this page</h1>
        <p className="module-note">The link may be old or mistyped. Pick a tool from the menu, or start again from the home page.</p>
        <div className="not-found-actions">
          <Link className="run-button" href="/">Go to home</Link>
          <Link className="secondary-button" href="/reports">Your reports</Link>
        </div>
      </div>
    </section>
  );
}
