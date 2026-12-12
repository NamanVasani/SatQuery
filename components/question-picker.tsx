'use client';
import type { QuestionCard } from '@/lib/questions';

// The first three questions show as large radio cards; the rest sit under
// "More questions" (opened automatically when the picked one is there).
const SHOWN = 3;

export default function QuestionPicker<Id extends string>({
  label,
  questions,
  value,
  onChange,
  disabled,
}: {
  label: string;
  questions: ReadonlyArray<QuestionCard<Id>>;
  value: Id;
  onChange: (id: Id) => void;
  disabled?: boolean;
}) {
  const card = (item: QuestionCard<Id>) => (
    <label key={item.id} className="question-card" data-selected={item.id === value}>
      <input
        type="radio"
        name={label}
        value={item.id}
        checked={item.id === value}
        onChange={() => onChange(item.id)}
      />
      <strong>{item.label}</strong>
      <span>{item.description}</span>
    </label>
  );
  const first = questions.slice(0, SHOWN);
  const more = questions.slice(SHOWN);
  const pickedInMore = more.some((item) => item.id === value);
  return (
    <fieldset className="question-picker" disabled={disabled}>
      <legend>
        {label} <span>· pick one of {questions.length}</span>
      </legend>
      <div className="question-grid" role="radiogroup" aria-label={label}>
        {first.map(card)}
        {more.length > 0 && (
          <details className="more-questions" open={pickedInMore || undefined}>
            <summary>More questions ({more.length})</summary>
            <div className="question-grid">{more.map(card)}</div>
          </details>
        )}
      </div>
    </fieldset>
  );
}
