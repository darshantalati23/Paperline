import type { Classification, ReviewQuestion } from '../api';
import { CLASSIFICATION_LABEL } from '../labels';

export type Filter = 'all' | Classification | 'marked';

export const FILTERS: { id: Filter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'correct', label: 'Correct' },
  { id: 'partial', label: 'Partial' },
  { id: 'incorrect', label: 'Incorrect' },
  { id: 'unanswered', label: 'Unanswered' },
  { id: 'marked', label: 'Marked' },
];

/** Single letter shown next to each number so colour is never the only signal. */
const CODE: Record<Classification, string> = { correct: 'C', partial: 'P', incorrect: 'W', unanswered: 'U' };

export function matches(q: ReviewQuestion, f: Filter) {
  return f === 'all' || (f === 'marked' ? q.response.marked_for_review : q.classification === f);
}

export function FilterBar({
  questions,
  filter,
  onChange,
}: {
  questions: ReviewQuestion[];
  filter: Filter;
  onChange: (f: Filter) => void;
}) {
  return (
    <div role="group" aria-label="Filter questions" className="stu-filters">
      {FILTERS.map((f) => {
        const count = questions.filter((q) => matches(q, f.id)).length;
        return (
          <button
            key={f.id}
            type="button"
            className="stu-filter"
            aria-pressed={filter === f.id}
            onClick={() => onChange(f.id)}
          >
            {f.label} <span className="tabular">{count}</span>
          </button>
        );
      })}
    </div>
  );
}

export function Navigator({ questions, visible }: { questions: ReviewQuestion[]; visible: Set<string> }) {
  return (
    <nav aria-label="Question navigator" className="stu-nav">
      <ol className="stu-nav-grid">
        {questions.map((q) => {
          const shown = visible.has(q.key);
          const label = `Question ${q.number}, ${CLASSIFICATION_LABEL[q.classification]}${q.response.marked_for_review ? ', marked for review' : ''}`;
          return (
            <li key={q.key}>
              <a
                href={`#q-${q.key}`}
                className={`stu-nav-item stu-c-${q.classification}`}
                data-dim={!shown || undefined}
                aria-label={label}
                title={label}
                onClick={(e) => {
                  const el = document.getElementById(`q-${q.key}`);
                  if (el) {
                    e.preventDefault();
                    el.scrollIntoView({ block: 'start' });
                    el.focus({ preventScroll: true });
                  }
                }}
              >
                <span className="tabular">{q.number}</span>
                <span className="stu-nav-code" aria-hidden="true">{CODE[q.classification]}{q.response.marked_for_review ? '*' : ''}</span>
              </a>
            </li>
          );
        })}
      </ol>
      <ul className="stu-legend" aria-label="Legend">
        {(Object.keys(CODE) as Classification[]).map((c) => (
          <li key={c}><span className={`stu-legend-swatch stu-c-${c}`}><span aria-hidden="true">{CODE[c]}</span></span> {CLASSIFICATION_LABEL[c]}</li>
        ))}
        <li><span className="stu-legend-swatch"><span aria-hidden="true">*</span></span> Marked for review</li>
      </ul>
    </nav>
  );
}
