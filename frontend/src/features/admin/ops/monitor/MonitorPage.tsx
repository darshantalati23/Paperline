/** /admin/exams/:examId/monitor — live attempt table (HTTP polling). */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useParams } from 'react-router';
import { AdminPage } from '@/app/layouts';
import { ErrorNotice, Loading } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { formatDateTime, formatTime, pluralize } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { ExamTabs } from '../../shared/ExamTabs';
import { examApi, liveApi } from '../client';
import { relativeTime } from '../shared/bits';
import { ConfirmDialog } from '../shared/ConfirmDialog';
import { useNow, usePageVisible } from '../shared/hooks';
import type { MonitorRow } from '../types';
import { EventDrawer } from './EventDrawer';

const POLL_MS = 5000;
const REASON: Record<string, string> = {
  manual: 'Submitted by student', expired: 'Time expired', forced: 'Force-submitted', integrity: 'Tab-switch limit', exam_closed: 'Examination closed',
};

export function MonitorPage() {
  const { examId = '' } = useParams();
  const visible = usePageVisible();
  const exam = useResource(() => examApi.get(examId), [examId]);
  const monitor = useResource((signal) => liveApi.monitor(examId, signal), [examId], { pollMs: POLL_MS, enabled: visible });
  const limit = exam.data?.policies?.integrity?.tab_switch_limit ?? null;

  // Local clock corrected by the server's clock, so "12 s ago" is right even if this computer's clock is off.
  const skew = useRef(0);
  const [fetchedAt, setFetchedAt] = useState<number | null>(null);
  useEffect(() => {
    if (!monitor.data) return;
    skew.current = Date.parse(monitor.data.server_now) - Date.now();
    setFetchedAt(Date.now());
  }, [monitor.data]);
  const now = useNow(1000) + skew.current;

  const [filter, setFilter] = useState<'all' | 'in_progress' | 'submitted' | 'violations'>('all');
  const [query, setQuery] = useState('');
  const [force, setForce] = useState<MonitorRow | null>(null);
  const [closing, setClosing] = useState(false);
  const [timeline, setTimeline] = useState<MonitorRow | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (monitor.data?.attempts ?? []).filter((r) => {
      if (filter === 'in_progress' && r.status !== 'in_progress') return false;
      if (filter === 'submitted' && r.status !== 'submitted') return false;
      if (filter === 'violations' && r.violation_count === 0) return false;
      return !q || `${r.student.display_name} ${r.student.username}`.toLowerCase().includes(q);
    });
  }, [monitor.data, filter, query]);

  const run = async (fn: () => Promise<string>, done: () => void) => {
    setBusy(true);
    setActionError(null);
    try {
      setMessage(await fn());
      done();
      await Promise.all([monitor.reload(), exam.reload()]);
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const data = monitor.data;
  const status = data?.exam.status ?? exam.data?.status;
  const polling = !visible ? 'paused (tab hidden)' : monitor.error ? 'retrying' : `every ${POLL_MS / 1000} s`;

  return (
    <>
      <ExamTabs examId={examId} title={data?.exam.title ?? exam.data?.title ?? 'Examination'} status={status} />
      <AdminPage wide>
        <div className="ops-toolbar">
          <div className="ops-live" role="status" aria-live="off">
            <span className={`ops-dot ${visible && !monitor.error ? 'is-live' : ''}`} aria-hidden="true" />
            <span>
              Last updated {fetchedAt ? formatTime(new Date(fetchedAt).toISOString()) : '—'} · refreshing {polling}
            </span>
            <button type="button" className="btn btn-sm" onClick={() => void monitor.reload()}>Refresh now</button>
          </div>
          <div className="ops-spacer" />
          {status === 'closed' ? (
            <span className="tag">Closed {formatDateTime(data?.exam.closed_at)}</span>
          ) : (
            <button type="button" className="btn btn-danger" disabled={status !== 'published'} onClick={() => setClosing(true)}>Close examination</button>
          )}
        </div>
        {message && <div className="notice notice-success mb-3" role="status">{message}</div>}
        {monitor.error && <div className="mb-3"><ErrorNotice message={monitor.error} onRetry={() => void monitor.reload()} /></div>}
        {actionError && <div className="mb-3"><ErrorNotice message={actionError} /></div>}

        {!data ? (
          monitor.error ? null : <Loading />
        ) : (
          <>
            <dl className="ops-stats" aria-label="Attempt counts">
              <div><dt>In progress</dt><dd>{data.counts.in_progress}</dd></div>
              <div><dt>Submitted</dt><dd>{data.counts.submitted}</dd></div>
              <div><dt>Started in total</dt><dd>{data.counts.attempts}</dd></div>
              <div><dt>With tab switches</dt><dd>{data.counts.with_violations}</dd></div>
              <div><dt>Questions</dt><dd>{data.exam.question_count}</dd></div>
            </dl>
            <p className="ops-hint mb-2">Students who have not started yet are not listed.</p>
            <div className="ops-toolbar" role="search">
              <div className="field">
                <label className="field-label" htmlFor="m-q">Student</label>
                <input id="m-q" className="input" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Name or username" />
              </div>
              <div className="field">
                <label className="field-label" htmlFor="m-f">Show</label>
                <select id="m-f" className="select" value={filter} onChange={(e) => setFilter(e.target.value as typeof filter)}>
                  <option value="all">All attempts</option>
                  <option value="in_progress">In progress</option>
                  <option value="submitted">Submitted</option>
                  <option value="violations">With tab switches</option>
                </select>
              </div>
            </div>
            {rows.length === 0 ? (
              <p className="text-sm text-soft">{data.attempts.length === 0 ? 'Nobody has started this examination yet.' : 'No attempts match the filter.'}</p>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <caption className="sr-only">Attempts</caption>
                  <thead>
                    <tr>
                      <th scope="col">Student</th>
                      <th scope="col">Status</th>
                      <th scope="col">Started</th>
                      <th scope="col">Deadline</th>
                      <th scope="col">Answered</th>
                      <th scope="col">Section</th>
                      <th scope="col">Last activity</th>
                      <th scope="col" className="num">Tab switches</th>
                      <th scope="col">Submit reason</th>
                      <th scope="col"><span className="sr-only">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => {
                      const over = limit != null && r.violation_count > limit;
                      return (
                        <tr key={r.attempt_id}>
                          <td><div className="font-medium">{r.student.display_name}</div><div className="text-xs text-mute">{r.student.username}</div></td>
                          <td>{r.status === 'in_progress' ? <span className="tag tag-info">In progress</span> : <span className="tag tag-forest">Submitted</span>}</td>
                          <td>{formatTime(r.started_at)}</td>
                          <td>{r.deadline_at ? formatTime(r.deadline_at) : '—'}</td>
                          <td>
                            <span className="tabular">{r.answered}/{r.total_questions}</span>
                            <progress className="ops-progress" max={Math.max(1, r.total_questions)} value={r.answered} aria-label={`${r.answered} of ${r.total_questions} answered`} />
                            {r.marked_for_review > 0 && <div className="text-xs text-mute">{r.marked_for_review} marked</div>}
                          </td>
                          <td>{r.current_section?.title ?? '—'}</td>
                          <td className="tabular">{r.status === 'in_progress' ? relativeTime(r.last_activity_at, now) : relativeTime(r.submitted_at, now)}</td>
                          <td className="num">
                            {over ? <span className="tag tag-danger">{r.violation_count} over limit {limit}</span> : r.violation_count}
                          </td>
                          <td>{r.submit_reason ? REASON[r.submit_reason] ?? r.submit_reason : '—'}</td>
                          <td>
                            <div className="flex gap-1 justify-end">
                              <button type="button" className="btn btn-sm" onClick={() => setTimeline(r)} aria-label={`Timeline of ${r.student.display_name}`}>Timeline</button>
                              {r.status === 'in_progress' && (
                                <button type="button" className="btn btn-sm btn-danger" onClick={() => setForce(r)} aria-label={`Force submit ${r.student.display_name}`}>Force submit</button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </AdminPage>

      <ConfirmDialog
        open={Boolean(force)} title="Force-submit this attempt?" confirmLabel="Force submit" danger busy={busy}
        onCancel={() => setForce(null)}
        onConfirm={() => force && void run(async () => { await liveApi.forceSubmit(force.attempt_id); return `${force.student.display_name}'s attempt was submitted.`; }, () => setForce(null))}
      >
        {force && <p><strong>{force.student.display_name}</strong> has answered {force.answered} of {force.total_questions} questions. Their attempt ends immediately, the answers saved so far are graded, and the student cannot continue or start again. This cannot be undone. The action is recorded in the audit log.</p>}
      </ConfirmDialog>
      <ConfirmDialog
        open={closing} title="Close the examination?" confirmLabel="Close examination" danger busy={busy}
        onCancel={() => setClosing(false)}
        onConfirm={() => void run(async () => { const r = await liveApi.close(examId); return `Examination closed; ${pluralize(r.finalised_attempts, 'in-progress attempt')} finalised.`; }, () => setClosing(false))}
      >
        <p>No student can start a new attempt, and every attempt still in progress ({data?.counts.in_progress ?? 0}) is submitted now with the answers saved so far. This cannot be undone.</p>
      </ConfirmDialog>
      <EventDrawer row={timeline} onClose={() => setTimeline(null)} />
    </>
  );
}
