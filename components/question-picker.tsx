'use client';
import type { QuestionCard } from '@/lib/questions';

// Every supported question stays visible as a card; exactly one is picked.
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
  return (
    <fieldset className="question-picker" disabled={disabled}>
      <legend>
        {label} <span>· pick one of {questions.length}</span>
      </legend>
      <div className="question-grid" role="radiogroup" aria-label={label}>
        {questions.map((item) => (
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
        ))}
      </div>
    </fieldset>
  );
}
