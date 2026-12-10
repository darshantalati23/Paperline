import { useEffect, useMemo, useState } from 'react';
import { ErrorNotice, Loading } from '@/components/ui';
import { ApiError, errorMessage } from '@/lib/api';
import { formatDateTime, userTimeZone } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { liveApi } from '../client';
import { toLocalInput } from '../monitor/AttemptDialogs';
import type { ReleaseFlag, ReleaseMode, ReleasePolicy } from '../types';

const FLAGS: { key: ReleaseFlag; label: string; help: string; reveals?: boolean }[] = [
  { key: 'scores', label: 'Scores', help: 'Total score and result summary for each student.' },
  { key: 'breakdown', label: 'Breakdown', help: 'Counts, accuracy, sections, topics and time allocation.' },
  { key: 'ranks', label: 'Ranks', help: 'Rank and percentile under the ranking policy.' },
  { key: 'cohort', label: 'Cohort statistics', help: 'Anonymised mean, median and spread (hidden for cohorts under 5).' },
  { key: 'responses', label: 'Own responses', help: 'Each student sees what they answered, with per-question marks.', reveals: true },
  { key: 'answers', label: 'Answer keys', help: 'Correct options and explanations.', reveals: true },
  { key: 'solutions', label: 'Worked solutions', help: 'Solution text of every question.', reveals: true },
];
const MODES: { value: ReleaseMode; label: string; help: string }[] = [
  { value: 'manual', label: 'Manual: take effect now', help: 'Changes apply immediately, if allowed.' },
  { value: 'after_close', label: 'After close: when nobody can still attempt', help: 'Selected items appear once the examination is closed or its last possible deadline has passed.' },
  { value: 'scheduled', label: 'Scheduled: at a set time', help: 'Selected items appear at the chosen time, but never while grading is incomplete or, for answers, while anyone can still attempt.' },
];
const ERR_HELP: Record<string, string> = {
  exam_still_running: 'Responses, answer keys and solutions reveal the paper, so they cannot be released while anybody could still attempt: while the start window is open, an attempt is running, or a retake or accommodation is still possible. Close the examination first, or use “After close” or “Scheduled” and the release will wait.',
  grading_incomplete: 'Some submitted attempts have a grading error or are not graded yet. Resolve them on the Grading page, then release.',
  not_published: 'The examination is not published.',
};

function blockedText(b: ReleasePolicy['blocked']): string | null {
  if (!b) return null;
  if (typeof b === 'string') return b;
  return b.message ?? b.reason ?? b.code ?? null;
}

/** Granular release editor: seven independent flags, a mode and an optional schedule. */
export function ReleaseEditor({ examId, onChanged }: { examId: string; onChanged?: () => void }) {
  const state = useResource(() => liveApi.releaseState(examId), [examId]);
  const policy = state.data?.policy;
  const [flags, setFlags] = useState<Record<ReleaseFlag, boolean> | null>(null);
  const [mode, setMode] = useState<ReleaseMode>('manual');
  const [at, setAt] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ code: string; message: string } | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  useEffect(() => {
    if (!policy) return;
    setFlags({ ...policy.flags });
    setMode(policy.mode);
    setAt(policy.release_at ? toLocalInput(new Date(policy.release_at)) : '');
  }, [policy]);

  const dirty = useMemo(() => {
    if (!policy || !flags) return false;
    const sameFlags = (Object.keys(flags) as ReleaseFlag[]).every((k) => flags[k] === policy.flags[k]);
    const sameAt = (policy.release_at ? toLocalInput(new Date(policy.release_at)) : '') === at;
    return !sameFlags || mode !== policy.mode || (mode === 'scheduled' && !sameAt);
  }, [policy, flags, mode, at]);

  if (state.loading && !state.data) return <Loading label="Loading release settings…" />;
  if (state.error && !state.data) return <ErrorNotice message={state.error} onRetry={() => void state.reload()} />;
  if (!policy || !flags) return null;

  const scheduleInvalid = mode === 'scheduled' && (at === '' || Number.isNaN(Date.parse(at)));
  const revealing = FLAGS.filter((f) => f.reveals && flags[f.key]);

  const save = async () => {
    setBusy(true);
    setError(null);
    setSaved(null);
    try {
      const next = await liveApi.release(examId, { flags, mode, release_at: mode === 'scheduled' ? new Date(at).toISOString() : null });
      state.setData(next);
      setSaved('Release settings saved.');
      onChanged?.();
    } catch (err) {
      setError({ code: err instanceof ApiError ? err.code : '', message: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const statusOf = (k: ReleaseFlag) => {
    const since = policy.released_at[k];
    if (policy.effective[k]) return <span className="tag tag-success">Released{since ? ` ${formatDateTime(since)}` : ''}</span>;
    if (policy.pending.includes(k)) return <span className="tag tag-warning">Waiting</span>;
    return <span className="tag">Not released</span>;
  };
  const blocked = blockedText(policy.blocked);

  return (
    <section aria-labelledby="release-title" className="ops-block">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="release-title" className="text-lg">Release to students</h2>
        <span className="ops-hint">Administrators always see everything.</span>
      </div>
      <p className="ops-hint">Each item is independent. Un-ticking an item that is already released withdraws it.</p>
      {blocked && <div className="notice notice-warning mt-2" role="status">Waiting: {blocked}</div>}

      <fieldset className="ops-flags mt-2">
        <legend className="sr-only">What students can see</legend>
        {FLAGS.map((f) => (
          <label key={f.key} className={`ops-flag ${flags[f.key] ? 'is-on' : ''}`}>
            <input type="checkbox" checked={flags[f.key]} onChange={(e) => { setFlags({ ...flags, [f.key]: e.target.checked }); setSaved(null); }} />
            <span className="ops-flag-text">
              <span className="font-medium">{f.label}</span>{' '}
              {f.reveals && <span className="tag tag-warning" title="Reveals the paper">reveals answers</span>}
              <span className="block text-xs text-soft">{f.help}</span>
            </span>
            <span className="ops-flag-status">{statusOf(f.key)}</span>
          </label>
        ))}
      </fieldset>

      {revealing.length > 0 && (
        <p className="ops-hint mt-2">
          {revealing.map((f) => f.label).join(', ')} reveal the paper. With “Manual” they are refused while anybody could still attempt (open start window, running attempt, possible retake or accommodation). With “After close” or “Scheduled” they wait until that is over.
        </p>
      )}

      <div className="ops-toolbar mt-3">
        <div className="field">
          <label className="field-label" htmlFor="rel-mode">When</label>
          <select id="rel-mode" className="select" value={mode} onChange={(e) => { setMode(e.target.value as ReleaseMode); setSaved(null); }}>
            {MODES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
          </select>
        </div>
        {mode === 'scheduled' && (
          <div className="field">
            <label className="field-label" htmlFor="rel-at">Release at ({userTimeZone})</label>
            <input id="rel-at" className="input" type="datetime-local" value={at} onChange={(e) => { setAt(e.target.value); setSaved(null); }} aria-invalid={scheduleInvalid} />
          </div>
        )}
        <button type="button" className="btn btn-primary" disabled={busy || !dirty || scheduleInvalid} onClick={() => void save()}>{busy ? 'Saving…' : 'Save release settings'}</button>
        {!dirty && !saved && <span className="text-xs text-mute">No unsaved changes.</span>}
        {saved && <span className="text-sm text-success" role="status">{saved}</span>}
      </div>
      <p className="ops-hint">{MODES.find((m) => m.value === mode)?.help}{mode === 'scheduled' && ` Times are shown and entered in your timezone (${userTimeZone}).`}</p>
      {policy.mode === 'scheduled' && policy.release_at && <p className="ops-hint">Currently scheduled for {formatDateTime(policy.release_at)} ({userTimeZone}).</p>}

      {error && (
        <div className="notice notice-danger mt-3" role="alert">
          <strong>{error.message}</strong>
          {ERR_HELP[error.code] && <span className="block mt-1">{ERR_HELP[error.code]}</span>}
        </div>
      )}
    </section>
  );
}
