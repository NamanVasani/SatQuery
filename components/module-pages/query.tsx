'use client';
import Link from 'next/link';
import { Bot, Send } from 'lucide-react';
import PlacePicker from '@/components/place-picker';
import ObservationSettings from '@/components/observation-settings';
import { useSatQuery } from '@/components/satquery-provider';
export default function QueryPage() {
  const {
    status,
    hasSelectedLocation,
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
          Ask a question about the selected area. SatQuery opens the right page
          and shows the answer with images and graphs.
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
                  Choose an area and ask about vegetation, water, built-up
                  changes, radar or land cover.
                </span>
              </p>
            </div>
            <div className="suggestions">
              <p>Try a question</p>
              {[
                'How green is this area right now?',
                'Compare water between 2020 and 2024',
                'Is this area heavily urbanized?',
                'Is there flood water? Check with SAR radar',
                'What is the land cover of this area?',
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
              Satellite image question
              <textarea
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                aria-label="Satellite image question"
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
              !hasSelectedLocation ||
              status === 'searching' ||
              question.trim().length < 3
            }
          >
            <Send size={17} />
            {status === 'searching'
              ? 'Working on it…'
              : 'Ask'}
          </button>
          <p className="module-note">
            Comparing many places, like “Which of India’s 10 biggest cities lost the most greenery?”{' '}
            <Link href="/ask/places">Ask about many places →</Link>
          </p>
          {error && (
            <p className="api-error" role="alert">
              {error}
            </p>
          )}
        </section>
      </div>
    </section>
  );
}
