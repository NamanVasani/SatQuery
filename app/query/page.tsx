'use client';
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
    queryPlan,
  } = useSatQuery();
  return (
    <section className="module-page">
      <header className="page-heading">
        <p>LOCAL ANALYSIS COPILOT</p>
        <h1>AI Query</h1>
        <span>
          Ask a satellite question. Your local LLM chooses a tool and opens its
          analysis page.
        </span>
      </header>
      <div className="analysis-workspace">
        <section className="module-card analysis-controls">
          <h2>Area & observation</h2>
          <PlacePicker />
          <ObservationSettings mode="current" />
        </section>
        <section className="module-card query-view">
          <div className="query-settings">
            <div className="agent-intro">
              <div>
                <Bot size={22} />
              </div>
              <p>
                <b>Analysis copilot</b>
                <span>
                  Choose an area and ask about vegetation, water, built-up
                  changes, radar or land cover.
                </span>
              </p>
            </div>
            <div className="suggestions">
              <p>TRY A QUESTION</p>
              {[
                'How green is this area right now?',
                'Compare water between 2020 and 2024',
                'Is this area heavily urbanized?',
                'Analyze infrastructure with SAR radar',
                'Segment land cover with deep learning',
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
              ? 'Planning locally…'
              : 'Ask AI and run analysis'}
          </button>
          <p className="module-note">
            Common secrets and contact details are filtered before local
            planning. Imagery, uploaded files and coordinates stay out of the
            LLM request.
          </p>
          {queryPlan && (
            <p className="module-note">
              {queryPlan.model} · DLP{' '}
              {queryPlan.privacy.redacted_categories.length
                ? `filtered ${queryPlan.privacy.redacted_categories.join(', ')}`
                : 'checked'}{' '}
              · processed locally
            </p>
          )}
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
