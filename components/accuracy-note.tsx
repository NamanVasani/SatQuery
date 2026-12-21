import { MODEL_ACCURACY } from "@/lib/model-accuracy";

/** "How accurate is this?" box with the headline numbers from docs/MODEL_ACCURACY.md. */
export default function AccuracyNote({ models }: { models: (keyof typeof MODEL_ACCURACY)[] }) {
  return (
    <section className="accuracy-note" aria-label="How accurate is this?">
      <h2>How accurate is this?</h2>
      {models.flatMap((model) => MODEL_ACCURACY[model]).map((note) => (
        <div key={note.title}>
          <p>
            <strong>{note.title}:</strong> {note.headline}. <span className="accuracy-verdict">{note.verdict}</span>
          </p>
          <p>{note.detail}</p>
        </div>
      ))}
      <p>All numbers come from tests on places and questions the models never saw while learning.</p>
    </section>
  );
}
