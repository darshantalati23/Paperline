/** /admin/exams/:examId/monitor — live attempt table (HTTP polling with backoff). */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useParams } from 'react-router';
import { AdminPage } from '@/app/layouts';
import { ErrorNotice, Loading } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { formatDateTime, formatDuration, formatTime, pluralize } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { ExamTabs } from '../../shared/ExamTabs';
import { examApi, liveApi } from '../client';
import { relativeTime } from '../shared/bits';
import { ConfirmDialog } from '../shared/ConfirmDialog';
import { useNow, usePageVisible } from '../shared/hooks';
import type { AttemptTiming, MonitorRow } from '../types';
import { Announcements } from './Announcements';
import { AdjustDialog, PauseDialog } from './AttemptDialogs';
import { ConnectionBadge, CONNECTION_HELP, CONNECTION_LABEL } from './ConnectionBadge';
import { EventDrawer } from './EventDrawer';
import { IncidentsDrawer } from './IncidentsDrawer';
import { usePolling } from './usePolling';

const POLL_MS = 10_000;
const REASON: Record<string, string> = {
  manual: 'Submitted by student', expired: 'Time expired', forced: 'Force-submitted', integrity: 'Tab-switch limit', exam_closed: 'Examination closed',
};
const FILTERS: { value: string; label: string; group: string }[] = [
  { value: '', label: 'All attempts', group: 'Status' },
  { value: 'in_progress', label: 'In progress', group: 'Status' },
  { value: 'submitted', label: 'Submitted', group: 'Status' },
  { value: 'paused', label: 'Paused', group: 'Status' },
  { value: 'online', label: 'Online', group: 'Connection' },
  { value: 'idle', label: 'Idle', group: 'Connection' },
  { value: 'offline', label: 'Offline', group: 'Connection' },
  { value: 'unknown', label: 'No signal', group: 'Connection' },
  { value: 'violations', label: 'With tab switches', group: 'Flags' },
  { value: 'grading_issue', label: 'With a grading issue', group: 'Flags' },
];

export function MonitorPage() {
  const { examId = '' } = useParams();
  const visible = usePageVisible();
  const exam = useResource(() => examApi.get(examId), [examId]);
  const [filter, setFilter] = useState('');
  const monitor = usePolling((signal) => liveApi.monitor(examId, signal, filter), [examId, filter], { baseMs: POLL_MS, visible });
  const limit = exam.data?.policies?.integrity?.tab_switch_limit ?? null;

  // Local clock corrected by the server's clock, so "12 s ago" is right even if this computer's clock is off.
  const skew = useRef(0);
  useEffect(() => {
    if (monitor.data) skew.current = Date.parse(monitor.data.server_now) - Date.now();
  }, [monitor.data]);
  const now = useNow(1000) + skew.current;

  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [force, setForce] = useState<MonitorRow | null>(null);
  const [bulk, setBulk] = useState(false);
  const [closing, setClosing] = useState(false);
  const [timeline, setTimeline] = useState<MonitorRow | null>(null);
  const [pause, setPause] = useState<{ row: MonitorRow; resume: boolean } | null>(null);
  const [adjust, setAdjust] = useState<MonitorRow | null>(null);
  const [incidents, setIncidents] = useState<{ attemptId: string | null; name?: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [timings, setTimings] = useState<Record<string, AttemptTiming>>({});
  const [timingVersion, setTimingVersion] = useState(0);

  const data = monitor.data;
  const attempts = data?.attempts ?? [];

  // Extra time and attempt number are not part of the monitor payload; read them from the timing endpoint
  // for running attempts, once per change of the running set (and after every action), not on every poll.
  const runningKey = attempts.filter((a) => a.status === 'in_progress').map((a) => `${a.attempt_id}:${a.paused ? 'p' : 'r'}`).join(',');
  useEffect(() => {
    const ids = attempts.filter((a) => a.status === 'in_progress').slice(0, 60).map((a) => a.attempt_id);
    if (ids.length === 0) return;
    let cancelled = false;
    void Promise.allSettled(ids.map((id) => liveApi.timing(id))).then((results) => {
      if (cancelled) return;
      setTimings((prev) => {
        const next = { ...prev };
        results.forEach((r, i) => { if (r.status === 'fulfilled') next[ids[i]] = r.value; });
        return next;
      });
    });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runningKey, timingVersion]);

  // Attempt ordinal per student (valid only for the unfiltered list, where every attempt is present).
  const ordinal = useMemo(() => {
    const map = new Map<string, number>();
    if (filter !== '') return map;
    const seen = new Map<number, number>();
    [...attempts].sort((a, b) => Date.parse(a.started_at ?? '') - Date.parse(b.started_at ?? '')).forEach((a) => {
      const n = (seen.get(a.student.id) ?? 0) + 1;
      seen.set(a.student.id, n);
      map.set(a.attempt_id, n);
    });
    return map;
  }, [attempts, filter]);

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return attempts.filter((r) => !q || `${r.student.display_name} ${r.student.username}`.toLowerCase().includes(q));
  }, [attempts, query]);
  const running = rows.filter((r) => r.status === 'in_progress');

  // Drop selections that are no longer running (submitted by the student meanwhile).
  useEffect(() => {
    setSelected((prev) => {
      const live = new Set(attempts.filter((a) => a.status === 'in_progress').map((a) => a.attempt_id));
      const next = new Set([...prev].filter((id) => live.has(id)));
      return next.size === prev.size ? prev : next;
    });
  }, [attempts]);

  const allRef = useRef<HTMLInputElement>(null);
  const allSelected = running.length > 0 && running.every((r) => selected.has(r.attempt_id));
  const someSelected = running.some((r) => selected.has(r.attempt_id));
  useEffect(() => { if (allRef.current) allRef.current.indeterminate = someSelected && !allSelected; }, [someSelected, allSelected]);

  const afterAction = (text: string) => {
    setMessage(text);
    setTimings({});
    setTimingVersion((v) => v + 1);
    monitor.reload();
    void exam.reload();
  };
  const run = async (fn: () => Promise<string>, done: () => void) => {
    setBusy(true);
    setActionError(null);
    try {
      const text = await fn();
      done();
      afterAction(text);
    } catch (err) {
      setActionError(errorMessage(err));
      done();
    } finally {
      setBusy(false);
    }
  };

  const status = data?.exam.status ?? exam.data?.status;
  const counts = data?.counts_unfiltered;
  const live = !visible ? 'paused while this tab is hidden' : monitor.failures > 0 ? 'reconnecting' : `every ${POLL_MS / 1000} s`;
  const retryIn = monitor.nextInMs ? Math.round(monitor.nextInMs / 1000) : null;
  const selectedRows = running.filter((r) => selected.has(r.attempt_id));

  const toggle = (id: string) => setSelected((prev) => { const n = new Set(prev); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  return (
    <>
      <ExamTabs examId={examId} title={data?.exam.title ?? exam.data?.title ?? 'Examination'} status={status} />
      <AdminPage wide>
        <div className="ops-toolbar">
          <div className="ops-live" role="status" aria-live="polite">
            <span className={`ops-dot ${visible && monitor.failures === 0 ? 'is-live' : monitor.failures > 0 ? 'is-warn' : ''}`} aria-hidden="true" />
            <span>
              {monitor.failures > 0 ? <strong>Reconnecting…</strong> : 'Live'} · last updated {monitor.fetchedAt ? formatTime(new Date(monitor.fetchedAt).toISOString()) : '—'} · refreshing {live}
              {monitor.failures > 0 && retryIn != null && ` · next try in ${retryIn} s`}
            </span>
            <button type="button" className="btn btn-sm" onClick={() => monitor.reload()}>Refresh now</button>
          </div>
          <div className="ops-spacer" />
          <button type="button" className="btn" onClick={() => setIncidents({ attemptId: null })}>Incidents</button>
          {status === 'closed' ? (
            <span className="tag">Closed {formatDateTime(data?.exam.closed_at)}</span>
          ) : (
            <button type="button" className="btn btn-danger" disabled={status !== 'published'} onClick={() => setClosing(true)}>Close examination</button>
          )}
        </div>
        {monitor.failures > 0 && (
          <div className="notice notice-warning mb-3" role="alert">
            Cannot reach the server ({monitor.error}). {data ? `The table below shows the data from ${formatTime(new Date(monitor.fetchedAt ?? Date.now()).toISOString())} and is not current.` : ''}{' '}
            Retrying automatically with increasing delays.
            <button type="button" className="btn btn-sm ml-2" onClick={() => monitor.reload()}>Try now</button>
          </div>
        )}
        {message && <div className="notice notice-success mb-3" role="status">{message}</div>}
        {actionError && <div className="mb-3"><ErrorNotice message={actionError} /></div>}

        {!data ? (
          monitor.failures > 0 ? null : <Loading />
        ) : (
          <div className="ops-stack">
            <dl className="ops-strip" aria-label="Attempt counts (all attempts, unfiltered)">
              <div><dt>In progress</dt><dd>{counts?.in_progress ?? data.counts.in_progress}</dd></div>
              <div><dt>Submitted</dt><dd>{(counts?.attempts ?? data.counts.attempts) - (counts?.in_progress ?? data.counts.in_progress)}</dd></div>
              <div><dt>Attempts</dt><dd>{counts?.attempts ?? data.counts.attempts}</dd></div>
              <div><dt>With tab switches</dt><dd>{counts?.with_violations ?? data.counts.with_violations}</dd></div>
              <div><dt>Grading issues</dt><dd>{counts?.grading_issues ?? 0}</dd></div>
              <div><dt>Questions</dt><dd>{data.exam.question_count}</dd></div>
              {counts?.by_connection && (['online', 'idle', 'offline', 'unknown'] as const).map((s) => (
                <div key={s} title={CONNECTION_HELP[s]}><dt>{CONNECTION_LABEL[s]}</dt><dd>{counts.by_connection[s] ?? 0}</dd></div>
              ))}
            </dl>
            <p className="ops-hint">Students who have not started yet are not listed. Connection comes from heartbeats sent every 15 s; browser telemetry is an indication, not proof.</p>

            <Announcements examId={examId} closed={status === 'closed'} />

            <div className="ops-toolbar ops-toolbar-tight" role="search">
              <div className="field">
                <label className="field-label" htmlFor="m-q">Student</label>
                <input id="m-q" className="input" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Name or email" />
              </div>
              <div className="field">
                <label className="field-label" htmlFor="m-f">Show</label>
                <select id="m-f" className="select" value={filter} onChange={(e) => { setFilter(e.target.value); setSelected(new Set()); }}>
                  {['Status', 'Connection', 'Flags'].map((g) => (
                    <optgroup key={g} label={g}>
                      {FILTERS.filter((f) => f.group === g).map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
                    </optgroup>
                  ))}
                </select>
              </div>
              {selectedRows.length > 0 && (
                <div className="ops-bulk" role="group" aria-label="Selected attempts">
                  <span className="text-sm">{selectedRows.length} selected</span>
                  <button type="button" className="btn btn-sm btn-danger" onClick={() => setBulk(true)}>Force submit selected</button>
                  <button type="button" className="btn btn-sm" onClick={() => setSelected(new Set())}>Clear selection</button>
                </div>
              )}
            </div>

            {rows.length === 0 ? (
              <p className="text-sm text-soft">{counts && counts.attempts === 0 ? 'Nobody has started this examination yet.' : 'No attempts match the filter.'}</p>
            ) : (
              <div className="table-wrap">
                <table className="table ops-monitor-table">
                  <caption className="sr-only">Attempts ({rows.length})</caption>
                  <thead>
                    <tr>
                      <th scope="col" className="ops-check-col">
                        <input ref={allRef} type="checkbox" aria-label="Select all running attempts" checked={allSelected} disabled={running.length === 0}
                          onChange={() => setSelected(allSelected ? new Set() : new Set(running.map((r) => r.attempt_id)))} />
                      </th>
                      <th scope="col">Student</th>
                      <th scope="col">Status</th>
                      <th scope="col">Connection</th>
                      <th scope="col">Last activity</th>
                      <th scope="col">Deadline</th>
                      <th scope="col">Progress</th>
                      <th scope="col" className="num">Tab switches</th>
                      <th scope="col">Grading</th>
                      <th scope="col"><span className="sr-only">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => {
                      const over = limit != null && r.violation_count > limit;
                      const t = timings[r.attempt_id];
                      const num = r.number ?? t?.number ?? ordinal.get(r.attempt_id);
                      const extra = r.extra_seconds ?? t?.extra_seconds ?? 0;
                      const adjusted = (t?.adjustments ?? []).reduce((sum, a) => sum + (a.kind === 'deadline_adjusted' && typeof a.delta_seconds === 'number' ? a.delta_seconds : 0), 0);
                      const pausedFor = t?.paused_total_seconds ?? 0;
                      const isRunning = r.status === 'in_progress';
                      const left = r.deadline_at ? Date.parse(r.deadline_at) - now : null;
                      return (
                        <tr key={r.attempt_id} className={selected.has(r.attempt_id) ? 'is-selected' : ''}>
                          <td className="ops-check-col">
                            {isRunning && <input type="checkbox" aria-label={`Select ${r.student.display_name}`} checked={selected.has(r.attempt_id)} onChange={() => toggle(r.attempt_id)} />}
                          </td>
                          <td>
                            <div className="font-medium">{r.student.display_name}{num != null && <span className="ops-attempt-no" title="Attempt number"> · attempt {num}</span>}</div>
                            <div className="text-xs text-mute">{r.student.username}</div>
                          </td>
                          <td>
                            {isRunning ? <span className="tag tag-info">In progress</span> : <span className="tag tag-forest">Submitted</span>}
                            {r.paused && <span className="tag tag-warning ml-1">Paused</span>}
                            {r.submit_reason && <div className="text-xs text-mute">{REASON[r.submit_reason] ?? r.submit_reason}</div>}
                          </td>
                          <td>{isRunning ? <ConnectionBadge info={r.connection} now={now} /> : <span className="text-mute">—</span>}</td>
                          <td className="tabular">
                            {isRunning ? relativeTime(r.last_activity_at, now) : relativeTime(r.submitted_at, now)}
                            {isRunning && r.current_section && <div className="text-xs text-mute">{r.current_section.title}</div>}
                          </td>
                          <td className="tabular">
                            {r.deadline_at ? formatTime(r.deadline_at) : '—'}
                            {isRunning && extra !== 0 && <div className="text-xs"><span className="tag tag-info" title="Accommodation granted to this student before the attempt">{extra > 0 ? '+' : ''}{Math.round(extra / 60)} min accommodation</span></div>}
                            {isRunning && adjusted !== 0 && <div className="text-xs"><span className="tag tag-info" title="Deadline adjusted by an administrator during the attempt">{adjusted > 0 ? '+' : ''}{Math.round(adjusted / 60)} min adjusted</span></div>}
                            {isRunning && pausedFor > 0 && <div className="text-xs text-mute">paused {formatDuration(pausedFor)} so far</div>}
                            {isRunning && !r.paused && left != null && <div className="text-xs text-mute">{left > 0 ? `${Math.ceil(left / 60000)} min left` : 'overdue'}</div>}
                            {r.paused && <div className="text-xs text-mute">clock stopped</div>}
                          </td>
                          <td>
                            <span className="tabular">{r.answered}/{r.total_questions}</span>
                            <progress className="ops-progress" max={Math.max(1, r.total_questions)} value={r.answered} aria-label={`${r.answered} of ${r.total_questions} answered`} />
                            {r.marked_for_review > 0 && <div className="text-xs text-mute">{r.marked_for_review} marked</div>}
                          </td>
                          <td className="num">
                            {over ? <span className="tag tag-danger">{r.violation_count} over limit {limit}</span> : r.violation_count}
                          </td>
                          <td>
                            {!r.grading ? <span className="text-mute">—</span>
                              : r.grading.status === 'graded' ? <span className="text-soft">Graded</span>
                                : <span className="tag tag-danger">{r.grading.status === 'error' ? 'Error' : 'Pending'}</span>}
                          </td>
                          <td>
                            <div className="ops-actions">
                              {isRunning && (r.paused
                                ? <button type="button" className="btn btn-sm" onClick={() => setPause({ row: r, resume: true })} aria-label={`Resume ${r.student.display_name}`}>Resume</button>
                                : <button type="button" className="btn btn-sm" onClick={() => setPause({ row: r, resume: false })} aria-label={`Pause ${r.student.display_name}`}>Pause</button>)}
                              {isRunning && <button type="button" className="btn btn-sm" onClick={() => setAdjust(r)} aria-label={`Adjust deadline of ${r.student.display_name}`}>Adjust time</button>}
                              {isRunning && <button type="button" className="btn btn-sm btn-danger" onClick={() => setForce(r)} aria-label={`Force submit ${r.student.display_name}`}>Force submit</button>}
                              <button type="button" className="btn btn-sm" onClick={() => setTimeline(r)} aria-label={`Timeline of ${r.student.display_name}`}>Timeline</button>
                              <button type="button" className="btn btn-sm" onClick={() => setIncidents({ attemptId: r.attempt_id, name: r.student.display_name })} aria-label={`Incidents of ${r.student.display_name}`}>Incidents</button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </AdminPage>

      <ConfirmDialog
        open={Boolean(force)} title="Force-submit this attempt?" confirmLabel="Force submit" danger busy={busy}
        onCancel={() => setForce(null)}
        onConfirm={() => force && void run(async () => { await liveApi.forceSubmit(force.attempt_id); return `${force.student.display_name}'s attempt was submitted.`; }, () => setForce(null))}
      >
        {force && <p><strong>{force.student.display_name}</strong> has answered {force.answered} of {force.total_questions} questions. Their attempt ends immediately, the answers saved so far are graded, and the student cannot continue. This cannot be undone. The action is recorded in the audit log.</p>}
      </ConfirmDialog>
      <ConfirmDialog
        open={bulk} title={`Force-submit ${pluralize(selectedRows.length, 'attempt')}?`} confirmLabel={`Force submit ${selectedRows.length}`} danger busy={busy}
        onCancel={() => setBulk(false)}
        onConfirm={() => void run(async () => {
          const r = await liveApi.bulkForceSubmit(examId, selectedRows.map((x) => x.attempt_id));
          setSelected(new Set());
          return `${pluralize(r.submitted.length, 'attempt')} submitted${r.skipped.length ? `; ${r.skipped.length} skipped (already submitted or not found)` : ''}.`;
        }, () => setBulk(false))}
      >
        <p>These attempts end immediately and the answers saved so far are graded. Students cannot continue. This cannot be undone; every attempt is recorded in the audit log.</p>
        <ul className="ops-names">{selectedRows.map((r) => <li key={r.attempt_id}>{r.student.display_name} <span className="text-mute">({r.answered}/{r.total_questions} answered)</span></li>)}</ul>
      </ConfirmDialog>
      <ConfirmDialog
        open={closing} title="Close the examination?" confirmLabel="Close examination" danger busy={busy}
        onCancel={() => setClosing(false)}
        onConfirm={() => void run(async () => { const r = await liveApi.close(examId); return `Examination closed; ${pluralize(r.finalised_attempts, 'in-progress attempt')} finalised.`; }, () => setClosing(false))}
      >
        <p>No student can start a new attempt, and every attempt still in progress ({counts?.in_progress ?? data?.counts.in_progress ?? 0}) is submitted now with the answers saved so far. This cannot be undone.</p>
      </ConfirmDialog>
      <PauseDialog row={pause?.row ?? null} resume={pause?.resume ?? false} onClose={() => setPause(null)} onDone={(m) => { setPause(null); afterAction(m); }} />
      <AdjustDialog
        row={adjust} hardClose={Boolean(exam.data?.hard_close)} closesAt={exam.data?.closes_at ?? null}
        onClose={() => setAdjust(null)} onDone={(m) => { setAdjust(null); afterAction(m); }}
      />
      <EventDrawer row={timeline} onClose={() => setTimeline(null)} />
      <IncidentsDrawer examId={examId} attemptId={incidents?.attemptId ?? null} studentName={incidents?.name} open={Boolean(incidents)} onClose={() => setIncidents(null)} />
    </>
  );
}
