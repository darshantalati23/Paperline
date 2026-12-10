import { formatScore } from '@/lib/format';
import { Loading } from '@/components/ui';
import { IssueList } from '../shared/bits';
import type { ValidationResult } from '../types';

const CLASS_LABEL: Record<string, string> = { correct: 'Correct', partial: 'Partial', incorrect: 'Incorrect', unanswered: 'Unanswered' };
const CLASS_TAG: Record<string, string> = { correct: 'tag-success', partial: 'tag-info', incorrect: 'tag-danger', unanswered: '' };

/** Findings, score range, the student-facing marking line and the scoring truth table. */
export function ValidationPreview({ result, error, stale }: { result: ValidationResult | null; error: string | null; stale: boolean }) {
  if (error) return <div className="notice notice-danger" role="alert">Validation could not run: {error}</div>;
  if (!result) return <Loading label="Checking the policy…" />;
  const errors = result.issues.filter((i) => i.level === 'error').length;
  const warnings = result.issues.length - errors;
  const table = result.truth_table;

  return (
    <div className={stale ? 'ops-stale' : ''} aria-busy={stale}>
      <section className="ops-block" aria-labelledby="check-title">
        <h3 id="check-title">
          Checks{' '}
          <span className="text-sm font-normal text-soft">
            {errors === 0 && warnings === 0 ? 'No problems found' : `${errors} error${errors === 1 ? '' : 's'}, ${warnings} warning${warnings === 1 ? '' : 's'}`}
            {stale && ' · updating…'}
          </span>
        </h3>
        <IssueList issues={result.issues} empty={<p className="ops-hint">Structure, references to options and unreachable rules were checked.</p>} />
        {errors > 0 && <p className="ops-hint">Errors block saving. Warnings do not, but read them: they usually mean a rule or option never takes effect.</p>}
      </section>

      {result.bounds && (
        <section className="ops-block" aria-labelledby="bounds-title">
          <h3 id="bounds-title">Score range</h3>
          <p>
            Lowest <strong className="tabular">{formatScore(result.bounds.display_min)}</strong>, highest{' '}
            <strong className="tabular">{formatScore(result.bounds.display_max)}</strong> for the sample question.
          </p>
          {result.summary && (
            <p className="mt-1 text-sm">
              <span className="text-soft">Students see: </span>
              <q>{result.summary}</q>
            </p>
          )}
        </section>
      )}

      <section className="ops-block" aria-labelledby="truth-title">
        <h3 id="truth-title">Scoring truth table</h3>
        {!table ? (
          <p className="ops-hint">
            {errors > 0 ? 'Fix the errors above to see how every selection is scored.' : 'A truth table is available for choice questions only.'}
          </p>
        ) : (
          <>
            <p className="ops-hint">
              {table.exhaustive
                ? `Every possible selection, including no selection (${table.rows.length} rows).`
                : 'Representative sample only: no selection, each single option, the correct set, the correct set plus or minus one option, and all options.'}
            </p>
            <div className="table-wrap ops-truth">
              <table className="table ops-compact">
                <caption className="sr-only">Score for each selection</caption>
                <thead>
                  <tr>
                    <th scope="col">Selected</th>
                    <th scope="col" className="num">Score</th>
                    <th scope="col">Result</th>
                    <th scope="col">Why</th>
                  </tr>
                </thead>
                <tbody>
                  {table.rows.map((r, i) => (
                    <tr key={i}>
                      <td className="mono">{r.selected.length ? r.selected.join(', ') : '(none)'}</td>
                      <td className="num">{formatScore(r.display_score ?? r.score)}</td>
                      <td>
                        <span className={`tag ${CLASS_TAG[r.classification] ?? ''}`}>{CLASS_LABEL[r.classification] ?? r.classification}</span>
                      </td>
                      <td className="text-soft">{r.explanation}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
