import { useEffect, useState } from 'react';
import { Dialog } from '@/components/Dialog';
import { ErrorNotice, Loading } from '@/components/ui';
import { ApiError, errorMessage } from '@/lib/api';
import { formatDateTime } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { gradingOpsApi } from '../client';
import type { Appeal, AppealStatus, GradeRuns } from '../types';

const STATUS_LABEL: Record<AppealStatus, string> = { open: 'Open', under_review: 'Under review', accepted: 'Accepted', rejected: 'Rejected', resolved: 'Resolved' };
const STATUS_TAG: Record<AppealStatus, string> = { open: 'tag-warning', under_review: 'tag-info', accepted: 'tag-success', rejected: 'tag-danger', resolved: 'tag-forest' };
const NEXT: Record<AppealStatus, AppealStatus[]> = {
  open: ['under_review', 'accepted', 'rejected', 'resolved'],
  under_review: ['accepted', 'rejected', 'resolved'],
  accepted: ['resolved'],
  rejected: [],
  resolved: [],
};
const CATEGORY: Record<string, string> = {
  wrong_key: 'Answer key is wrong', ambiguous: 'Question is ambiguous', content_error: 'Content error', wrong_marking: 'Marking is wrong', technical: 'Technical problem', other: 'Other',
};
const ERR: Record<string, string> = { invalid_transition: 'That status change is not allowed from the current status.' };

function ReviewDialog({ appeal, runs, label, onClose, onSaved }: { appeal: Appeal | null; runs: GradeRuns | null; label: (k: string) => string; onClose: () => void; onSaved: () => void }) {
  const [status, setStatus] = useState<AppealStatus | ''>('');
  const [response, setResponse] = useState('');
  const [runId, setRunId] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ code: string; message: string } | null>(null);
  useEffect(() => {
    if (!appeal) return;
    setStatus('');
    setResponse(appeal.admin_response);
    const linked = runs?.runs.find((r) => r.number === appeal.regrade_run);
    setRunId(linked?.id ?? '');
    setError(null);
  }, [appeal?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!appeal) return <Dialog open={false} onClose={onClose} title="Appeal">{null}</Dialog>;
  const allowed = NEXT[appeal.status];
  const needsResponse = status === 'rejected' && response.trim() === '';
  const linkable = [...(runs?.runs ?? [])].reverse().filter((r) => r.kind === 'regrade');
  const initialRun = runs?.runs.find((r) => r.number === appeal.regrade_run)?.id ?? '';
  const dirty = status !== '' || response !== appeal.admin_response || runId !== initialRun;

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const body: { status?: AppealStatus; admin_response?: string; regrade_run_id?: string | null } = {};
      if (status) body.status = status;
      if (response !== appeal.admin_response) body.admin_response = response.trim();
      if (runId !== initialRun) body.regrade_run_id = runId || null;
      await gradingOpsApi.updateAppeal(appeal.id, body);
      onSaved();
    } catch (err) {
      setError({ code: err instanceof ApiError ? err.code : '', message: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open onClose={onClose} dismissible={!busy} width={620} title={`Appeal from ${appeal.student?.display_name ?? 'student'}`}
      footer={<>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>Close</button>
        <button type="button" className="btn btn-primary" onClick={() => void save()} disabled={busy || !dirty || needsResponse}>{busy ? 'Saving…' : 'Save'}</button>
      </>}
    >
      <p className="text-sm"><strong>{appeal.question_title || label(appeal.question_key)}</strong> · {CATEGORY[appeal.category] ?? appeal.category}</p>
      <p className="ops-hint">Filed {formatDateTime(appeal.created_at)} · status <span className={`tag ${STATUS_TAG[appeal.status]}`}>{STATUS_LABEL[appeal.status]}</span>{appeal.resolved_by && ` · by ${appeal.resolved_by}`}</p>
      <blockquote className="ops-quote">{appeal.message}</blockquote>
      <p className="ops-hint">Accepting an appeal does not change any marks. Run a regrade on the Regrade tab, then link its grade run here.</p>

      <div className="field mt-3">
        <label className="field-label" htmlFor="ap-status">Move to</label>
        <select id="ap-status" className="select" value={status} onChange={(e) => setStatus(e.target.value as AppealStatus | '')} disabled={allowed.length === 0}>
          <option value="">{allowed.length === 0 ? `${STATUS_LABEL[appeal.status]} (final)` : `Keep ${STATUS_LABEL[appeal.status].toLowerCase()}`}</option>
          {allowed.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
        </select>
        <span className="field-hint">Workflow: open → under review → accepted or rejected → resolved.</span>
      </div>
      <div className="field mt-3">
        <label className="field-label" htmlFor="ap-resp">Response to the student{status === 'rejected' ? ' (required to reject)' : ''}</label>
        <textarea id="ap-resp" className="textarea" rows={3} maxLength={4000} value={response} onChange={(e) => setResponse(e.target.value)} aria-invalid={needsResponse} />
      </div>
      <div className="field mt-3">
        <label className="field-label" htmlFor="ap-run">Linked regrade (optional)</label>
        <select id="ap-run" className="select" value={runId} onChange={(e) => setRunId(e.target.value)}>
          <option value="">None</option>
          {linkable.map((r) => <option key={r.id} value={r.id}>Revision {r.number} · {formatDateTime(r.created_at)}{r.reason ? ` · ${r.reason.slice(0, 40)}` : ''}</option>)}
        </select>
      </div>
      {error && <div className="notice notice-danger mt-3" role="alert">{error.message}{ERR[error.code] && <span className="block mt-1">{ERR[error.code]}</span>}</div>}
    </Dialog>
  );
}

export function AppealsPanel({ examId, runs, label, onChanged }: { examId: string; runs: GradeRuns | null; label: (k: string) => string; onChanged: () => void }) {
  const [filter, setFilter] = useState('');
  const list = useResource(() => gradingOpsApi.appeals(examId, filter || undefined), [examId, filter]);
  const [active, setActive] = useState<Appeal | null>(null);
  const counts = list.data?.counts;
  return (
    <section aria-labelledby="appeals-title" className="ops-block">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <h2 id="appeals-title" className="text-lg">Appeals</h2>
        <div className="field">
          <label className="field-label" htmlFor="ap-filter">Show</label>
          <select id="ap-filter" className="select" value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="">All appeals</option>
            {(Object.keys(STATUS_LABEL) as AppealStatus[]).map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}{counts ? ` (${counts[s]})` : ''}</option>)}
          </select>
        </div>
      </div>
      <p className="ops-hint">Students can report a question after their scores are released. An appeal does not change marks by itself.</p>
      {list.loading && !list.data ? <Loading /> : list.error ? <ErrorNotice message={list.error} onRetry={() => void list.reload()} /> : (list.data?.appeals.length ?? 0) === 0 ? (
        <p className="mt-2 text-sm text-soft">{filter ? 'No appeals with this status.' : 'No appeals have been filed.'}</p>
      ) : (
        <div className="table-wrap mt-2">
          <table className="table ops-compact">
            <caption className="sr-only">Appeals</caption>
            <thead><tr><th scope="col">Student</th><th scope="col">Question</th><th scope="col">Category</th><th scope="col">Message</th><th scope="col">Status</th><th scope="col">Regrade</th><th scope="col">Filed</th><th scope="col"><span className="sr-only">Review</span></th></tr></thead>
            <tbody>
              {list.data!.appeals.map((a) => (
                <tr key={a.id}>
                  <td className="font-medium">{a.student?.display_name ?? '—'}</td>
                  <td>{a.question_title || label(a.question_key)}</td>
                  <td>{CATEGORY[a.category] ?? a.category}</td>
                  <td className="ops-clip" title={a.message}>{a.message}</td>
                  <td><span className={`tag ${STATUS_TAG[a.status]}`}>{STATUS_LABEL[a.status]}</span></td>
                  <td>{a.regrade_run != null ? `Revision ${a.regrade_run}` : <span className="text-mute">—</span>}</td>
                  <td>{formatDateTime(a.created_at)}</td>
                  <td><button type="button" className="btn btn-sm" onClick={() => setActive(a)} aria-label={`Review appeal from ${a.student?.display_name ?? 'student'}`}>Review</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <ReviewDialog appeal={active} runs={runs} label={label} onClose={() => setActive(null)} onSaved={() => { setActive(null); void list.reload(); onChanged(); }} />
    </section>
  );
}
