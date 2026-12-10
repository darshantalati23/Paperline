import { useState } from 'react';
import { ApiError, errorMessage } from '@/lib/api';
import { formatScore, pluralize } from '@/lib/format';
import { gradingOpsApi } from '../client';
import { ConfirmDialog } from '../shared/ConfirmDialog';
import type { Adjustment, RegradePreview, RegradeRow } from '../types';
import { AdjustmentForm } from './AdjustmentForm';
import { CLASS_LABEL, KIND_LABEL, type ExamQuestion } from './questions';

/** One-line description of an adjustment, using question labels. */
export function describeAdjustment(a: Adjustment, label: (k: string) => string): string {
  const q = label(a.question_key);
  switch (a.kind) {
    case 'replace_key': return `${q}: new answer key ${JSON.stringify(a.answer_key)}`;
    case 'accept_answers': return `${q}: also accept ${JSON.stringify(a.values)}${a.field ? ` in field ${String(a.field)}` : ''}`;
    case 'numeric_tolerance': return `${q}: tolerance ${a.absolute != null ? `± ${String(a.absolute)}` : `${String(a.relative)} relative`}${a.field ? ` in field ${String(a.field)}` : ''}`;
    case 'award_full': return `${q}: full marks for ${a.scope === 'all' ? 'everyone' : 'everyone who attempted it'}`;
    case 'drop': return `${q}: dropped from score and maximum`;
    case 'marking_params': return `${q}: marking ${Object.entries((a.params ?? {}) as Record<string, string>).map(([k, v]) => `${k} ${v}`).join(', ')}`;
    case 'reset': return `${q}: all overrides removed`;
    default: return `${q}: ${a.kind}`;
  }
}

const STALE_CODES: Record<string, string> = {
  preview_stale: 'The outcome has changed since the preview (a new submission arrived, or another regrade ran). Nothing was applied. Preview again to see the current effect.',
  regrade_in_progress: 'Another regrade or retry is running for this examination. Wait a moment, then preview and apply again.',
  regrade_would_error: 'Applying this would leave at least one attempt with a grading error, so it was refused. Check the adjustments (for example an answer key that does not fit the question).',
};

const toNum = (exact: string) => (exact.includes('/') ? Number(exact.split('/')[0]) / Number(exact.split('/')[1]) : Number(exact));

function Delta({ row }: { row: RegradeRow }) {
  const d = row.delta ? toNum(row.delta.exact) : 0;
  if (!row.changed || d === 0) return <span className="text-mute">0</span>;
  return <span className={d > 0 ? 'ops-up' : 'ops-down'}>{d > 0 ? '▲ +' : '▼ '}{formatScore(row.delta!.display)}</span>;
}

function PreviewTable({ preview, label, onHistory }: { preview: RegradePreview; label: (k: string) => string; onHistory: (row: RegradeRow) => void }) {
  const s = preview.summary;
  const [onlyChanged, setOnlyChanged] = useState(true);
  const rows = onlyChanged ? preview.rows.filter((r) => r.changed || r.errors.length > 0) : preview.rows;
  const moves = Object.entries(s.questions);
  return (
    <div>
      <dl className="ops-strip" aria-label="Preview summary">
        <div><dt>Attempts checked</dt><dd>{s.attempts}</dd></div>
        <div><dt>Marks change</dt><dd>{s.changed}</dd></div>
        <div><dt>Unchanged</dt><dd>{s.unchanged}</dd></div>
        <div><dt>Gain</dt><dd>{s.gained}</dd></div>
        <div><dt>Lose</dt><dd>{s.lost}</dd></div>
        <div><dt>Maximum changes</dt><dd>{s.max_changed}</dd></div>
        <div><dt>Rank changes</dt><dd>{s.rank_changed}</dd></div>
        <div><dt>Net marks</dt><dd>{toNum(s.total_delta.exact) > 0 ? '+' : ''}{formatScore(s.total_delta.display)}</dd></div>
        <div><dt>Errors</dt><dd className={s.errors > 0 ? 'text-danger' : ''}>{s.errors}</dd></div>
      </dl>
      {s.errors > 0 && <div className="notice notice-danger mt-2" role="alert">{pluralize(s.errors, 'attempt')} would end up with a grading error. Applying is refused until the adjustments are fixed.</div>}
      {s.max_changed > 0 && (
        <p className="ops-hint mt-2">The maximum marks change for {pluralize(s.max_changed, 'attempt')} (a dropped question lowers the denominator), so compare totals together with the maximum, not alone.</p>
      )}
      {moves.length > 0 && (
        <div className="table-wrap mt-2">
          <table className="table ops-compact">
            <caption className="sr-only">Effect per question</caption>
            <thead><tr><th scope="col">Question</th><th scope="col" className="num">Attempts changed</th><th scope="col">Classification moves</th></tr></thead>
            <tbody>
              {moves.map(([key, v]) => (
                <tr key={key}>
                  <td>{label(key)}</td>
                  <td className="num">{v.attempts_changed}</td>
                  <td>{Object.entries(v.classification_moves).map(([m, n]) => <span key={m} className="ops-move">{n} × {m.split('->').map((c) => CLASS_LABEL[c] ?? c).join(' → ')}</span>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2 mt-3">
        <h3 className="text-base">Per student</h3>
        <label className="ops-inline-check"><input type="checkbox" checked={onlyChanged} onChange={(e) => setOnlyChanged(e.target.checked)} /> Only students whose marks change</label>
      </div>
      {rows.length === 0 ? <p className="mt-2 text-sm text-soft">No student’s marks change.</p> : (
        <div className="table-wrap mt-2">
          <table className="table ops-compact">
            <caption className="sr-only">Old and new marks per student</caption>
            <thead>
              <tr>
                <th scope="col">Student</th>
                <th scope="col" className="num">Now</th>
                <th scope="col" className="num">After</th>
                <th scope="col" className="num">Change</th>
                <th scope="col" className="num">Rank</th>
                <th scope="col">Questions affected</th>
                <th scope="col"><span className="sr-only">History</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.attempt_id}>
                  <td><div className="font-medium">{r.student.display_name}</div><div className="text-xs text-mute">attempt {r.attempt_number}{!r.counts_for_ranking && ' · not counted for rank'}</div></td>
                  <td className="num">{r.old.total ? formatScore(r.old.total.display) : '—'} / {r.old.max ? formatScore(r.old.max.display) : '—'}</td>
                  <td className="num">
                    {r.new.total ? formatScore(r.new.total.display) : '—'} / {r.new.max ? formatScore(r.new.max.display) : '—'}
                    {r.max_changed && <div className="text-xs text-warning">maximum changes</div>}
                  </td>
                  <td className="num"><Delta row={r} /></td>
                  <td className="num">
                    {r.old.rank ?? '—'} → {r.new.rank ?? '—'}
                    {r.rank_change ? <div className={`text-xs ${r.rank_change > 0 ? 'ops-up' : 'ops-down'}`}>{r.rank_change > 0 ? `▲ up ${r.rank_change}` : `▼ down ${-r.rank_change}`}</div> : null}
                  </td>
                  <td>
                    {r.errors.length > 0 && <span className="tag tag-danger">Would error</span>}
                    <ul className="ops-errlist">
                      {r.classification_changes.map((c, i) => (
                        <li key={i}>{label(c.question_key)}: {CLASS_LABEL[c.old.classification] ?? c.old.classification} ({formatScore(c.old.score)}) → {CLASS_LABEL[c.new.classification] ?? c.new.classification} ({formatScore(c.new.score)})</li>
                      ))}
                    </ul>
                  </td>
                  <td><button type="button" className="btn btn-sm" onClick={() => onHistory(r)} aria-label={`Grade history of ${r.student.display_name}`}>History</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export function RegradeBuilder({ examId, questions, label, effective, onApplied, onHistory }: {
  examId: string;
  questions: ExamQuestion[];
  label: (k: string) => string;
  effective: Adjustment[];
  onApplied: () => void;
  onHistory: (attemptId: string, student: string) => void;
}) {
  const [list, setList] = useState<Adjustment[]>([]);
  const [reason, setReason] = useState('');
  const [preview, setPreview] = useState<RegradePreview | null>(null);
  const [busy, setBusy] = useState<'preview' | 'apply' | null>(null);
  const [error, setError] = useState<{ code: string; message: string } | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);

  const change = (next: Adjustment[]) => { setList(next); setPreview(null); setError(null); setDone(null); };
  const fail = (err: unknown) => setError({ code: err instanceof ApiError ? err.code : '', message: errorMessage(err) });

  const runPreview = async () => {
    setBusy('preview'); setError(null); setDone(null);
    try { setPreview(await gradingOpsApi.preview(examId, list, reason.trim())); } catch (err) { fail(err); setPreview(null); } finally { setBusy(null); }
  };
  const apply = async () => {
    if (!preview) return;
    setBusy('apply'); setError(null);
    try {
      const r = await gradingOpsApi.apply(examId, list, reason.trim(), preview.preview_token);
      setDone(`Regrade applied as grade revision ${r.run?.number ?? ''}: ${pluralize(r.summary.changed, 'attempt')} changed.`);
      setList([]); setPreview(null); setReason(''); setConfirm(false);
      onApplied();
    } catch (err) {
      fail(err);
      setConfirm(false);
      if (err instanceof ApiError && err.code === 'preview_stale') setPreview(null);
    } finally { setBusy(null); }
  };

  return (
    <section aria-labelledby="regrade-title" className="ops-stack">
      <div className="ops-block">
        <h2 id="regrade-title" className="text-lg">Regrade</h2>
        <p className="ops-hint">
          Adjustments never change the paper or the students’ saved answers. They are recorded as a new grade revision on top of the previous ones, and every student’s marks are recomputed.
          Published results update in place for students. You always see a preview first.
        </p>
        {effective.length > 0 && (
          <details className="mt-2">
            <summary className="cursor-pointer text-sm">Overrides already in effect ({effective.length})</summary>
            <ul className="ops-errlist mt-1">{effective.map((a, i) => <li key={i}>{describeAdjustment(a, label)}</li>)}</ul>
          </details>
        )}
        {questions.length === 0 ? <p className="mt-2 text-sm text-soft">This examination has no questions.</p> : (
          <div className="mt-3"><AdjustmentForm questions={questions} onAdd={(a) => change([...list, a])} /></div>
        )}
      </div>

      <div className="ops-block">
        <h3>Adjustments in this regrade ({list.length})</h3>
        {list.length === 0 ? <p className="mt-1 text-sm text-soft">None yet. Add at least one above. Later adjustments apply on top of earlier ones.</p> : (
          <ol className="ops-adjlist mt-2">
            {list.map((a, i) => (
              <li key={i}>
                <span className="tag">{KIND_LABEL[a.kind]}</span>
                <span className="ops-adj-text">{describeAdjustment(a, label)}</span>
                <button type="button" className="btn btn-sm btn-quiet" onClick={() => change(list.filter((_, j) => j !== i))} aria-label={`Remove adjustment ${i + 1}`}>Remove</button>
              </li>
            ))}
          </ol>
        )}
        <div className="field mt-3">
          <label className="field-label" htmlFor="rg-reason">Reason (required to apply, shown in the history)</label>
          <textarea id="rg-reason" className="textarea" rows={2} value={reason} maxLength={1000} onChange={(e) => { setReason(e.target.value); }} placeholder="e.g. Question 4 had two defensible answers; appeal #12" />
        </div>
        <div className="ops-row mt-3">
          <button type="button" className="btn" disabled={list.length === 0 || busy !== null} onClick={() => void runPreview()}>{busy === 'preview' ? 'Computing…' : 'Preview effect'}</button>
          <button type="button" className="btn btn-primary" disabled={!preview || preview.summary.errors > 0 || reason.trim() === '' || busy !== null} onClick={() => setConfirm(true)}>Apply regrade…</button>
          {preview && reason.trim() === '' && <span className="text-xs text-mute">Enter a reason to enable Apply.</span>}
        </div>
        {done && <div className="notice notice-success mt-3" role="status">{done}</div>}
        {error && (
          <div className="notice notice-danger mt-3" role="alert">
            <strong>{error.message}</strong>
            {STALE_CODES[error.code] && <span className="block mt-1">{STALE_CODES[error.code]}</span>}
          </div>
        )}
      </div>

      {preview && (
        <div className="ops-block" aria-live="polite">
          <h3>Preview: nothing has been changed yet</h3>
          <p className="ops-hint">Computed against grade revision {preview.base_run.number}. Totals show marks over the maximum for that student.</p>
          <div className="mt-2"><PreviewTable preview={preview} label={label} onHistory={(r) => onHistory(r.attempt_id, r.student.display_name)} /></div>
        </div>
      )}

      <ConfirmDialog open={confirm} title="Apply this regrade?" confirmLabel="Apply regrade" danger busy={busy === 'apply'} onCancel={() => setConfirm(false)} onConfirm={() => void apply()} error={null}>
        {preview && (
          <>
            <p>
              Marks change for <strong>{pluralize(preview.summary.changed, 'attempt')}</strong> ({preview.summary.gained} gain, {preview.summary.lost} lose); ranks change for {preview.summary.rank_changed}.
              If results are already released, students see the new marks immediately. The paper and saved answers stay untouched, and the previous marks remain in the grade history.
            </p>
            <p className="mt-2">Reason: {reason}</p>
            <p className="mt-2 text-soft">Applying cannot be undone directly; a later regrade can reverse it (use “Remove all overrides”). It is recorded in the audit log.</p>
          </>
        )}
      </ConfirmDialog>
    </section>
  );
}
