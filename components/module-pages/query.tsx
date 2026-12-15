'use client';
import Link from 'next/link';
import { Bot, Send } from 'lucide-react';
import PlacePicker from '@/components/place-picker';
import AccuracyNote from '@/components/accuracy-note';
import ObservationSettings from '@/components/observation-settings';
import { useSatQuery } from '@/components/satquery-provider';
export default function QueryPage() {
  const {
    status,
    question,
    setQuestion,
    runSmartQuery,
    error,
  } = useSatQuery();
  return (
    <section className="module-page">
      <header className="page-heading">
        <p>Ask in your own words</p>
        <h1>Ask about one area</h1>
        <span>
          Ask about any place on Earth in plain words. SatQuery finds the place,
          picks the right check (floods, flood risk, crops, land, night lights or
          city growth), opens it and shows the answer with pictures.
        </span>
      </header>
      <div className="analysis-workspace">
        <PlacePicker map />
        <section className="module-card query-view">
          <div className="query-settings">
            <div className="agent-intro">
              <div>
                <Bot size={22} />
              </div>
              <p>
                <b>Ask SatQuery</b>
                <span>
                  Name the place in your question, or choose an area on the map
                  and ask about “this area”.
                </span>
              </p>
            </div>
            <div className="suggestions">
              <p>Try a question</p>
              {[
                'Is Lagos at risk of flooding?',
                'Is Dhaka flooded right now?',
                'How healthy are the farms near Fresno, California?',
                'Where is coffee grown in Ethiopia?',
                'Did Lake Mead shrink between 2018 and 2024?',
                'How bright is Kyiv at night?',
                'How green is this area right now?',
              ].map((item) => (
                <button
                  key={item}
                  onClick={() => setQuestion(item)}
                  disabled={status === 'searching'}
                >
                  {item}
                  <span>↗</span>
                </button>
              ))}
            </div>
            <label className="module-field">
              Your question
              <textarea
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                aria-label="Your question"
                maxLength={500}
                disabled={status === 'searching'}
              />
            </label>
          </div>
          <details className="advanced-settings">
            <summary>Advanced settings</summary>
            <ObservationSettings mode="current" />
          </details>
          <button
            className="query-submit"
            type="button"
            aria-label="Send query"
            onClick={() => void runSmartQuery()}
            disabled={
              status === 'searching' ||
              question.trim().length < 3
            }
          >
            <Send size={17} />
            {status === 'searching'
              ? 'Understanding your question…'
              : 'Ask'}
          </button>
          <p className="module-note">
            Comparing many places, like “Which of Africa’s 10 biggest cities lost the most greenery?”{' '}
            <Link href="/ask/places">Ask about many places →</Link>
          </p>
          {error && (
            <p className="api-error" role="alert">
              {error}
            </p>
          )}
        </section>
      </div>
      <AccuracyNote models={['ask']} />
    </section>
  );
}
