import { useState } from 'react';
import { Dialog } from '@/components/Dialog';
import { ErrorNotice, Loading } from '@/components/ui';
import { formatDateTime, formatScore } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { gradingOpsApi, liveApi } from '../client';
import type { GradeRuns } from '../types';
import { describeAdjustment } from './RegradeBuilder';
import { CLASS_LABEL } from './questions';

const KIND: Record<string, string> = { initial: 'Initial grading', retry: 'Retry', regrade: 'Regrade' };

function summaryText(s: Record<string, unknown> | null): string {
  if (!s) return '—';
  const n = (k: string) => (typeof s[k] === 'number' ? (s[k] as number) : null);
  const parts: string[] = [];
  if (n('attempts') != null) parts.push(`${n('attempts')} attempts`);
  if (n('changed') != null) parts.push(`${n('changed')} changed`);
  if (n('rank_changed')) parts.push(`${n('rank_changed')} rank changes`);
  if (n('gained') || n('lost')) parts.push(`${n('gained') ?? 0} gained, ${n('lost') ?? 0} lost`);
  return parts.length ? parts.join(' · ') : '—';
}

/** Marks and per-question results of one attempt under every grade run. */
export function GradeHistoryDrawer({ attemptId, student, label, onClose }: { attemptId: string | null; student: string; label: (k: string) => string; onClose: () => void }) {
  const { data, error, loading, reload } = useResource(() => gradingOpsApi.history(attemptId!), [attemptId], { enabled: Boolean(attemptId) });
  return (
    <Dialog open={Boolean(attemptId)} onClose={onClose} width={640} className="ops-drawer" title={`Grade history: ${student}`}>
      {loading && !data ? <Loading /> : error ? <ErrorNotice message={error} onRetry={() => void reload()} /> : data && (
        <div>
          <p className="ops-hint">Every grading is kept. The latest revision ({data.current_run ? `#${data.current_run.number}` : '—'}) is what the student sees.</p>
          {[...data.revisions].reverse().map((rev, idx, arr) => {
            const prev = arr[idx + 1];
            const prevByKey = new Map((prev?.questions ?? []).map((q) => [q.question_key, q]));
            const changed = rev.questions.filter((q) => {
              const p = prevByKey.get(q.question_key);
              return prev && (!p || p.score !== q.score || p.classification !== q.classification || p.counted !== q.counted || p.status !== q.status);
            });
            return (
              <section key={rev.run} className="ops-rev">
                <h3 className="text-base">Revision {rev.run} <span className="tag">{KIND[rev.kind] ?? rev.kind}</span> {data.current_run?.number === rev.run && <span className="tag tag-forest">current</span>}</h3>
                <p className="text-sm">
                  <time dateTime={rev.created_at}>{formatDateTime(rev.created_at)}</time> · status {rev.status} · total <strong>{rev.total != null ? formatScore(rev.total) : '—'}</strong> / {rev.max != null ? formatScore(rev.max) : '—'}
                  {rev.reason && <span className="block text-soft">Reason: {rev.reason}</span>}
                </p>
                {prev ? (
                  changed.length === 0 ? <p className="text-sm text-soft">No question result differs from revision {prev.run}.</p> : (
                    <ul className="ops-errlist">
                      {changed.map((q) => {
                        const p = prevByKey.get(q.question_key);
                        return <li key={q.question_key}>{label(q.question_key)}: {p ? `${CLASS_LABEL[p.classification] ?? p.classification} (${p.score != null ? formatScore(p.score) : '—'})` : '—'} → {q.status === 'dropped' ? 'dropped' : `${CLASS_LABEL[q.classification] ?? q.classification} (${q.score != null ? formatScore(q.score) : '—'})`}{!q.counted && q.status !== 'dropped' && ' · not counted'}</li>;
                      })}
                    </ul>
                  )
                ) : <p className="text-sm text-soft">First grading of this attempt.</p>}
              </section>
            );
          })}
        </div>
      )}
    </Dialog>
  );
}

/** All grade runs of the exam (newest first), with a picker for one student's history. */
export function RunHistory({ examId, runs, label, onHistory }: { examId: string; runs: GradeRuns; label: (k: string) => string; onHistory: (attemptId: string, student: string) => void }) {
  const results = useResource(() => liveApi.results(examId), [examId]);
  const [pick, setPick] = useState('');
  const rows = results.data?.rows ?? [];
  return (
    <section aria-labelledby="runs-title" className="ops-block">
      <h2 id="runs-title" className="text-lg">Grade runs</h2>
      <p className="ops-hint">Each grading, retry and regrade is a numbered revision. The latest revision is current. Earlier results are kept for every student.</p>
      <div className="table-wrap mt-2">
        <table className="table ops-compact">
          <caption className="sr-only">Grade runs</caption>
          <thead><tr><th scope="col" className="num">#</th><th scope="col">Kind</th><th scope="col">When</th><th scope="col">By</th><th scope="col">Reason</th><th scope="col">Adjustments</th><th scope="col">Effect</th></tr></thead>
          <tbody>
            {[...runs.runs].reverse().map((r) => (
              <tr key={r.id}>
                <td className="num">{r.number}{runs.current_run?.id === r.id && <div className="text-xs text-forest">current</div>}</td>
                <td>{KIND[r.kind] ?? r.kind}</td>
                <td>{formatDateTime(r.created_at)}</td>
                <td>{r.actor ?? <span className="text-mute">system</span>}</td>
                <td>{r.reason || <span className="text-mute">—</span>}</td>
                <td>{r.adjustments.length === 0 ? <span className="text-mute">—</span> : <ul className="ops-errlist">{r.adjustments.map((a, i) => <li key={i}>{describeAdjustment(a, label)}</li>)}</ul>}</td>
                <td>{summaryText(r.summary)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="ops-toolbar mt-3">
        <div className="field">
          <label className="field-label" htmlFor="hist-pick">Grade history of one attempt</label>
          <select id="hist-pick" className="select" value={pick} onChange={(e) => setPick(e.target.value)}>
            <option value="">Choose a student…</option>
            {rows.map((r) => <option key={r.attempt_id} value={r.attempt_id}>{r.student.display_name}{(r.attempt_number ?? 1) > 1 ? ` (attempt ${r.attempt_number})` : ''}</option>)}
          </select>
        </div>
        <button type="button" className="btn" disabled={!pick} onClick={() => { const r = rows.find((x) => x.attempt_id === pick); if (r) onHistory(pick, r.student.display_name); }}>Show history</button>
      </div>
      {results.error && <div className="notice notice-danger mt-2" role="alert">{results.error}</div>}
    </section>
  );
}
