import type { Classification } from '../api';
import { CLASSIFICATION_LABEL } from '../labels';
import { SOLUTION_FILTERS, filterAvailable, type SolutionFilter } from '../results/derive';

/** Single letter shown next to each number so colour is never the only signal. */
const CODE: Record<Classification, string> = { correct: 'C', partial: 'P', incorrect: 'W', unanswered: 'U' };

export interface NavItem {
  key: string;
  number: number;
  classification: Classification | null | undefined;
  marked: boolean;
}

export function FilterBar({
  counts,
  filter,
  onChange,
  haveAnalytics,
  haveResponses,
}: {
  counts: Record<SolutionFilter, number>;
  filter: SolutionFilter;
  onChange: (f: SolutionFilter) => void;
  haveAnalytics: boolean;
  haveResponses: boolean;
}) {
  return (
    <div role="group" aria-label="Filter questions" className="stu-filters">
      {SOLUTION_FILTERS.filter((f) => filterAvailable(f.id, haveAnalytics, haveResponses)).map((f) => (
        <button key={f.id} type="button" className="stu-filter" aria-pressed={filter === f.id} onClick={() => onChange(f.id)}>
          {f.label} <span className="tabular">{counts[f.id]}</span>
        </button>
      ))}
    </div>
  );
}

export function Navigator({ items, visible }: { items: NavItem[]; visible: Set<string> }) {
  return (
    <nav aria-label="Question navigator" className="stu-nav">
      <ol className="stu-nav-grid">
        {items.map((q) => {
          const shown = visible.has(q.key);
          const cls = q.classification ?? undefined;
          const label = `Question ${q.number}${cls ? `, ${CLASSIFICATION_LABEL[cls]}` : ''}${q.marked ? ', marked for review' : ''}`;
          return (
            <li key={q.key}>
              <a
                href={`#q-${q.key}`}
                className={`stu-nav-item ${cls ? `stu-c-${cls}` : ''}`}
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
                {cls && <span className="stu-nav-code" aria-hidden="true">{CODE[cls]}{q.marked ? '*' : ''}</span>}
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
