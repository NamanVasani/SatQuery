"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Search } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { useSatQuery } from "@/components/satquery-provider";
import { RunError } from "@/components/ready-places";
import { MODULES } from "@/lib/modules";
import { keyTitle } from "@/lib/routes";

/** The example questions the old Ask SatQuery page had (each opens the right module). */
const EXAMPLES = [
  "Is Lagos at risk of flooding?",
  "Is Dhaka flooded right now?",
  "How healthy are the farms near Fresno, California?",
  "Where is coffee grown in Ethiopia?",
  "Did Lake Mead shrink between 2018 and 2024?",
  "How bright is Kyiv at night?",
];

/** Free NASA pictures on top of each Explore card (credited in the page footer). */
const PICTURES: Record<string, string> = {
  "/floods": "/backgrounds/thumb-floods.webp",
  "/farms": "/backgrounds/thumb-farms.webp",
  "/land": "/backgrounds/thumb-land.webp",
  "/night-lights": "/backgrounds/thumb-night.webp",
  "/city-report": "/backgrounds/thumb-city.webp",
  "/reports": "/backgrounds/thumb-reports.webp",
};

/** "Flood risk, Which crop and Night lights" */
function liveNames(live: readonly string[]) {
  const names = live.map((page) => keyTitle(page)?.split(" · ").pop() ?? "").filter(Boolean);
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names.join("");
}

export default function EarthHome() {
  const { question, setQuestion, runSmartQuery, status, error } = useSatQuery();
  const { light, live } = useAuth();
  const [text, setText] = useState("");
  // Set when the person asks; the question is asked once the page workspace holds it.
  const pending = useRef("");
  useEffect(() => {
    if (!pending.current || question !== pending.current) return;
    pending.current = "";
    void runSmartQuery();
  }, [question, runSmartQuery]);
  const ask = (value: string) => {
    const clean = value.trim();
    if (clean.length < 3 || status === "searching") return;
    setText(clean);
    pending.current = clean;
    setQuestion(clean);
  };
  const busy = status === "searching";
  const cards = [
    ...MODULES.map((m) => ({ href: m.href, title: m.title, text: light ? m.description.replace(" Any country.", "").replace("any city", "a city") : m.description })),
    { href: "/reports", title: "Reports", text: "Every analysis you ran: open it again, download a PDF or delete it." },
  ];
  return (
    <section className="module-page earth-home home-dashboard">
      <section className="module-card home-hero" aria-labelledby="home-title">
        <p className="panel-eyebrow">Your planet. Your perspective.</p>
        <h1 id="home-title">Explore our Earth.</h1>
        <p>
          Ask about any place on Earth in plain words. SatQuery finds the place, picks the right check (floods, flood
          risk, crops, land, night lights or city growth), opens it and shows the answer with pictures.
        </p>
        <form
          className="home-search"
          onSubmit={(event) => {
            event.preventDefault();
            ask(text);
          }}
        >
          <label className="home-search-box">
            <Search size={20} aria-hidden="true" />
            <span className="sr-only">Your question</span>
            <input
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder="Your question, for example: Is Dhaka flooded right now?"
              maxLength={500}
              disabled={busy}
            />
          </label>
          <button className="run-button" type="submit" disabled={busy || text.trim().length < 3}>
            {busy ? "Understanding…" : "Ask"}
          </button>
        </form>
        <div className="home-chips" aria-label="Try a question">
          {EXAMPLES.map((example) => (
            <button key={example} type="button" disabled={busy} onClick={() => ask(example)}>
              {example}
            </button>
          ))}
        </div>
        <p className="module-note home-search-note">
          {light
            ? `${liveNames(live)} work live for any city or area. The other tools show saved real results: open one and pick a ready place.`
            : "Name the place in your question, for example a city, a farm area or a country."}
        </p>
        {status === "error" && error && (
          <RunError message={error} />
        )}
      </section>

      <section className="home-section" aria-labelledby="explore-title">
        <h2 id="explore-title">Analysis tools</h2>
                <div className="home-cards">
          {cards.map((card) => (
            <Link key={card.href} href={card.href} className="module-card home-card">
              {/* eslint-disable-next-line @next/next/no-img-element -- small static NASA picture */}
              <img src={PICTURES[card.href]} alt="" loading="lazy" width={640} height={260} />
              <div>
                <strong>{card.title}</strong>
                <span>{card.text}</span>
                <em>Open {card.title} →</em>
              </div>
            </Link>
          ))}
        </div>
      </section>

      <details className="module-card image-credits">
        <summary>Image credits</summary>
        <ul>
          <li>
            Sign-in photo: “Coastal aerial view of Caramujeira in the Algarve” by Rcuri17,{" "}
            <a href="https://commons.wikimedia.org/wiki/File:Coastal_aerial_view_of_Caramujeira_in_the_Algarve.jpg" target="_blank" rel="noreferrer">
              Wikimedia Commons
            </a>
            ,{" "}
            <a href="https://creativecommons.org/licenses/by-sa/4.0/" target="_blank" rel="noreferrer">
              CC BY-SA 4.0
            </a>{" "}
            (cropped, mirrored, resized).
          </li>
          <li>Earth backgrounds and card pictures: NASA Visible Earth Blue Marble, Blue Marble Next Generation (topography and bathymetry), Earth&apos;s City Lights and Black Marble 2016. Public domain.</li>
          <li>Country borders on the backgrounds: Natural Earth. Public domain.</li>
        </ul>
      </details>
    </section>
  );
}
