import { useState } from 'react';
import { errorMessage } from '@/lib/api';
import { formatDateTime, pluralize } from '@/lib/format';
import { gradingOpsApi } from '../client';
import type { GradingIssues } from '../types';

const STATUS: Record<string, { label: string; tag: string; help: string }> = {
  error: { label: 'Error', tag: 'tag-danger', help: 'A question raised an error while grading. No score was stored, so the student’s mark was not lowered.' },
  pending: { label: 'Pending', tag: 'tag-warning', help: 'Submitted but not graded under the current rules (normally transient).' },
  stale: { label: 'Stale', tag: 'tag-warning', help: 'Graded under older overrides than the latest grade run.' },
};

/** Attempts that could not be graded, with retry per attempt and for all. */
export function IssuesPanel({ examId, issues, label, onChanged }: { examId: string; issues: GradingIssues; label: (key: string) => string; onChanged: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);

  const retry = async (attemptId: string | null) => {
    setBusy(attemptId ?? 'all');
    setError(null);
    setResult(null);
    try {
      const r = attemptId ? await gradingOpsApi.retryAttempt(attemptId) : await gradingOpsApi.retryAll(examId);
      setResult(`Retried ${pluralize(r.retried, 'attempt')}: ${r.fixed} fixed, ${r.still_error} still failing.`);
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };
  const c = issues.counts;
  const name = (a: GradingIssues['attempts'][number]) => (typeof a.student === 'string' ? a.student : a.student.display_name ?? a.student.username ?? a.attempt_id.slice(0, 8));

  return (
    <section aria-labelledby="issues-title" className="ops-block">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="issues-title" className="text-lg">Grading status</h2>
        <button type="button" className="btn btn-sm" disabled={c.problems === 0 || busy !== null} onClick={() => void retry(null)}>
          {busy === 'all' ? 'Retrying…' : `Retry all (${c.problems})`}
        </button>
      </div>
      <p className="mt-1 text-sm">
        <span className="tabular">{c.graded}</span> graded · <span className="tabular">{c.error}</span> with an error · <span className="tabular">{c.pending}</span> pending · {c.total} submitted
      </p>
      {c.problems === 0 && <p className="mt-1 text-sm text-soft">Every submitted attempt is graded. Nothing to retry.</p>}
      {result && <div className="notice notice-success mt-2" role="status">{result}</div>}
      {error && <div className="notice notice-danger mt-2" role="alert">{error}</div>}
      {issues.attempts.length > 0 && (
        <div className="table-wrap mt-2">
          <table className="table ops-compact">
            <caption className="sr-only">Attempts with grading problems</caption>
            <thead><tr><th scope="col">Student</th><th scope="col">Status</th><th scope="col">Detail</th><th scope="col">Updated</th><th scope="col"><span className="sr-only">Retry</span></th></tr></thead>
            <tbody>
              {issues.attempts.map((a) => (
                <tr key={a.attempt_id}>
                  <td className="font-medium">{name(a)}</td>
                  <td><span className={`tag ${STATUS[a.status]?.tag ?? ''}`} title={STATUS[a.status]?.help}>{STATUS[a.status]?.label ?? a.status}</span></td>
                  <td>
                    {a.errors.length === 0 ? <span className="text-mute">—</span> : (
                      <ul className="ops-errlist">
                        {a.errors.map((e, i) => <li key={i}><span className="font-medium">{e.question_key ? label(e.question_key) : 'Whole attempt'}</span>: <code className="mono">{e.error_class}</code> {e.message}</li>)}
                      </ul>
                    )}
                  </td>
                  <td>{formatDateTime(a.updated_at)}</td>
                  <td><button type="button" className="btn btn-sm" disabled={busy !== null} onClick={() => void retry(a.attempt_id)} aria-label={`Retry grading for ${name(a)}`}>{busy === a.attempt_id ? 'Retrying…' : 'Retry'}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
