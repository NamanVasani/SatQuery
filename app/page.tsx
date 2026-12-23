"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Check, Search } from "lucide-react";
import ExploreMap from "@/components/explore-map";
import PlacePicker from "@/components/place-picker";
import { useAuth } from "@/components/auth-provider";
import { useSatQuery } from "@/components/satquery-provider";
import { listReports } from "@/lib/reports";
import { MODULES } from "@/lib/modules";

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

function greeting(hour: number) {
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

function firstName(email: string | undefined) {
  const local = (email ?? "").split("@")[0].split(/[+._-]/)[0].replace(/\d+/g, "");
  return local ? local[0].toUpperCase() + local.slice(1) : "";
}

export default function EarthHome() {
  const { user } = useAuth();
  const { question, setQuestion, runSmartQuery, status, error, selectedOption } = useSatQuery();
  const [text, setText] = useState("");
  const [pending, setPending] = useState(false);
  const [hour, setHour] = useState<number | null>(null);
  const [reportCount, setReportCount] = useState(0);
  useEffect(() => {
    setHour(new Date().getHours());
    listReports()
      .then((reports) => setReportCount(reports.length))
      .catch(() => undefined);
  }, []);
  // The question is stored in the page workspace first; ask once it is there.
  useEffect(() => {
    if (!pending || question !== text.trim()) return;
    setPending(false);
    void runSmartQuery();
  }, [pending, question, text, runSmartQuery]);
  const ask = (value: string) => {
    const clean = value.trim();
    if (clean.length < 3 || status === "searching") return;
    setText(clean);
    setQuestion(clean);
    setPending(true);
  };
  const busy = status === "searching" || pending;
  const steps = [
    { title: "Search a country, or click it on the Earth.", done: Boolean(selectedOption) },
    { title: "Pick a state or city from the list.", done: Boolean(selectedOption && selectedOption.kind !== "country") },
    { title: "Zoom in and click the map to choose an area.", done: reportCount > 0 },
  ];
  const doneCount = steps.filter((step) => step.done).length;
  const name = firstName(user?.email);
  const cards = [
    ...MODULES.map((m) => ({ href: m.href, title: m.title, text: m.description })),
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
          Name the place in your question, or choose an area on the map below and ask about “this area”.
        </p>
        {status === "error" && error && (
          <p className="api-error" role="alert">
            {error}
          </p>
        )}
      </section>

      <section className="home-section" aria-labelledby="start-title">
        <h2 id="start-title">Start with a place</h2>
        <div className="home-progress">
          <span>
            {doneCount} of {steps.length} done
          </span>
          <progress max={steps.length} value={doneCount} aria-label="Get started progress" />
        </div>
        <ol className="home-steps">
          {steps.map((step, index) => (
            <li key={step.title} className="module-card" data-done={step.done || undefined}>
              <span className="home-step-mark" aria-hidden="true">
                {step.done ? <Check size={18} /> : index + 1}
              </span>
              <div>
                <strong>
                  {step.title}
                  {step.done && <span className="sr-only"> (done)</span>}
                </strong>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section className="home-section" aria-labelledby="explore-title">
        <h2 id="explore-title">Analysis tools</h2>
                <div className="home-cards">
          {cards.map((card) => (
            <Link key={card.href} href={card.href} className="module-card home-card">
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

      <section className="home-section" aria-labelledby="earth-title">
        <h2 id="earth-title">Where are we looking?</h2>
        <p className="home-section-sub">Choose a country, find a city, and zoom into the places that matter.</p>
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
            <Link className="module-link" href="/land">
              Run satellite analysis →
            </Link>
            <Link className="module-link" href="/reports">
              View your reports →
            </Link>
          </aside>
        </div>
      </section>
    </section>
  );
}
