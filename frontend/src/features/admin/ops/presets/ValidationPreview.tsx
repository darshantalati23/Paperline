import { formatScore } from '@/lib/format';
import { Loading } from '@/components/ui';
import { IssueList } from '../shared/bits';
import { PrecedencePanel, StaffExplanationPanel, StudentSeesPanel, WorkedExamples } from './ExplainPanels';
import type { PolicyCheck } from './policyTypes';

const CLASS_LABEL: Record<string, string> = { correct: 'Correct', partial: 'Partial', incorrect: 'Incorrect', unanswered: 'Unanswered' };
const CLASS_TAG: Record<string, string> = { correct: 'tag-success', partial: 'tag-info', incorrect: 'tag-danger', unanswered: '' };

/** Findings, score range, student-facing line vs private explanation, precedence and the scoring truth table. */
export function ValidationPreview({ result, error, stale }: { result: PolicyCheck | null; error: string | null; stale: boolean }) {
  if (error) return <div className="notice notice-danger" role="alert">Validation could not run: {error}</div>;
  if (!result) return <Loading label="Checking the policy…" />;
  const errors = result.issues.filter((i) => i.level === 'error').length;
  const warnings = result.issues.length - errors;
  const table = result.truth_table;
  const limits = table?.selection_limits;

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
        <IssueList issues={result.issues} empty={<p className="ops-hint">Structure, references to options, overlapping or unreachable rules and the default were checked.</p>} />
        {errors > 0 && <p className="ops-hint">Errors block saving. Warnings do not, but read them: they usually mean a rule or option never takes effect.</p>}
      </section>

      {result.bounds && (
        <section className="ops-block" aria-labelledby="bounds-title">
          <h3 id="bounds-title">Score range</h3>
          <p>
            Lowest <strong className="tabular">{formatScore(result.bounds.display_min)}</strong>, highest{' '}
            <strong className="tabular">{formatScore(result.bounds.display_max)}</strong> for the sample question.
          </p>
        </section>
      )}

      <StudentSeesPanel summary={result.summary} />
      <StaffExplanationPanel text={result.admin_explanation} />
      <WorkedExamples result={result} />
      <PrecedencePanel stats={result.rule_stats} />

      <section className="ops-block" aria-labelledby="truth-title">
        <h3 id="truth-title">Scoring truth table <span className="tag tag-warning">Private: staff only</span></h3>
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
              {limits?.max != null && ` Selections of more than ${limits.max} are rejected by the server, so they are not listed.`}
              {limits?.min != null && ` Selections below ${limits.min} are accepted and scored like any other answer (flagged "under minimum").`}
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
                        {r.under_min && <span className="tag tag-warning ml-1">under minimum</span>}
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
