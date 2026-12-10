import { useEffect, useState } from 'react';
import { Dialog } from '@/components/Dialog';
import { ApiError, errorMessage } from '@/lib/api';
import { formatDateTime, formatDuration, userTimeZone } from '@/lib/format';
import { liveApi } from '../client';
import type { MonitorRow } from '../types';

/** `Date` -> value for <input type="datetime-local"> in local time. */
export function toLocalInput(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

const ADJUST_HELP: Record<string, string> = {
  beyond_hard_close: 'This examination has a hard close: no attempt may run past it, whatever its accommodations or adjustments. Choose an earlier deadline.',
  deadline_before_section: 'In a sectional examination the new deadline must be after the start of the last section window.',
};

/** Pause or resume one attempt. A reason is optional but recorded in the audit log. */
export function PauseDialog({ row, resume, onClose, onDone }: { row: MonitorRow | null; resume: boolean; onClose: () => void; onDone: (message: string) => void }) {
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { setReason(''); setError(null); }, [row?.attempt_id, resume]);
  const submit = async () => {
    if (!row) return;
    setBusy(true);
    setError(null);
    try {
      if (resume) await liveApi.resume(row.attempt_id, reason.trim());
      else await liveApi.pause(row.attempt_id, reason.trim());
      onDone(`${row.student.display_name}'s clock was ${resume ? 'resumed' : 'paused'}.`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open={Boolean(row)} onClose={onClose} dismissible={!busy}
      title={row ? `${resume ? 'Resume' : 'Pause'} ${row.student.display_name}` : 'Pause'}
      footer={<>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>Cancel</button>
        <button type="button" className="btn btn-primary" onClick={() => void submit()} disabled={busy}>{busy ? 'Working…' : resume ? 'Resume clock' : 'Pause clock'}</button>
      </>}
    >
      <p className="text-sm">
        {resume
          ? 'The deadline moves later by the time the attempt was paused. Hard-close limits do not cap this extension.'
          : 'The student’s clock stops and the console shows the examination as paused. Answers cannot be changed while paused. Closing the examination still ends the attempt.'}
      </p>
      <div className="field mt-3">
        <label className="field-label" htmlFor="pause-reason">Reason (recorded in the audit log)</label>
        <input id="pause-reason" className="input" value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} placeholder="e.g. fire alarm, hardware fault" />
      </div>
      {error && <div className="notice notice-danger mt-3" role="alert">{error}</div>}
    </Dialog>
  );
}

/** Adjust the deadline of a running attempt: relative minutes or an exact time. */
export function AdjustDialog({ row, hardClose, closesAt, onClose, onDone }: {
  row: MonitorRow | null; hardClose: boolean; closesAt: string | null; onClose: () => void; onDone: (message: string) => void;
}) {
  const [mode, setMode] = useState<'minutes' | 'exact'>('minutes');
  const [minutes, setMinutes] = useState('10');
  const [exact, setExact] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ code: string; message: string } | null>(null);
  useEffect(() => {
    if (!row) return;
    setMode('minutes'); setMinutes('10'); setReason(''); setError(null);
    setExact(row.deadline_at ? toLocalInput(new Date(Date.parse(row.deadline_at) + 10 * 60_000)) : '');
  }, [row?.attempt_id]); // eslint-disable-line react-hooks/exhaustive-deps

  const parsedMinutes = Number(minutes);
  const minutesValid = minutes.trim() !== '' && Number.isFinite(parsedMinutes) && Math.abs(parsedMinutes) <= 1440 && Math.round(parsedMinutes * 60) !== 0;
  const exactValid = exact !== '' && !Number.isNaN(Date.parse(exact));
  const valid = mode === 'minutes' ? minutesValid : exactValid;
  const preview = row?.deadline_at
    ? mode === 'minutes' ? (minutesValid ? new Date(Date.parse(row.deadline_at) + parsedMinutes * 60_000).toISOString() : null) : exactValid ? new Date(exact).toISOString() : null
    : null;

  const submit = async () => {
    if (!row || !valid) return;
    setBusy(true);
    setError(null);
    try {
      const body = mode === 'minutes' ? { extra_seconds: Math.round(parsedMinutes * 60), reason: reason.trim() } : { deadline_at: new Date(exact).toISOString(), reason: reason.trim() };
      const t = await liveApi.adjustDeadline(row.attempt_id, body);
      onDone(`${row.student.display_name}'s deadline is now ${formatDateTime(t.deadline_at)}.`);
    } catch (err) {
      setError({ code: err instanceof ApiError ? err.code : '', message: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open={Boolean(row)} onClose={onClose} dismissible={!busy} width={560}
      title={row ? `Adjust deadline: ${row.student.display_name}` : 'Adjust deadline'}
      footer={<>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>Cancel</button>
        <button type="button" className="btn btn-primary" onClick={() => void submit()} disabled={busy || !valid}>{busy ? 'Working…' : 'Set deadline'}</button>
      </>}
    >
      {row && (
        <>
          <p className="text-sm">Current deadline <strong>{formatDateTime(row.deadline_at)}</strong>. Applies only to this attempt.</p>
          {hardClose && (
            <p className="notice notice-info mt-2 text-sm">
              This examination has a <strong>hard close</strong>{closesAt ? <> at {formatDateTime(closesAt)}</> : null}: no deadline can be later than that.
            </p>
          )}
          <fieldset className="ops-radios mt-3">
            <legend className="field-label">Change by</legend>
            <label className="ops-inline-check"><input type="radio" name="adj-mode" checked={mode === 'minutes'} onChange={() => setMode('minutes')} /> Minutes added (negative to shorten)</label>
            <label className="ops-inline-check"><input type="radio" name="adj-mode" checked={mode === 'exact'} onChange={() => setMode('exact')} /> Exact time ({userTimeZone})</label>
          </fieldset>
          {mode === 'minutes' ? (
            <div className="field mt-2 ops-narrow-field">
              <label className="field-label" htmlFor="adj-min">Minutes</label>
              <input id="adj-min" className="input tabular" type="number" step="1" min={-1440} max={1440} value={minutes} onChange={(e) => setMinutes(e.target.value)} aria-invalid={!minutesValid} />
              <span className="field-hint">Between -1440 and 1440; not zero.</span>
            </div>
          ) : (
            <div className="field mt-2 ops-narrow-field">
              <label className="field-label" htmlFor="adj-exact">New deadline ({userTimeZone})</label>
              <input id="adj-exact" className="input" type="datetime-local" value={exact} onChange={(e) => setExact(e.target.value)} aria-invalid={!exactValid} />
            </div>
          )}
          {preview && <p className="mt-2 text-sm">New deadline: <strong>{formatDateTime(preview)}</strong>{mode === 'minutes' && row.deadline_at && <span className="text-soft"> ({parsedMinutes > 0 ? '+' : ''}{formatDuration(Math.abs(parsedMinutes) * 60)})</span>}</p>}
          <div className="field mt-3">
            <label className="field-label" htmlFor="adj-reason">Reason (recorded in the audit log)</label>
            <input id="adj-reason" className="input" value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} placeholder="e.g. approved disruption" />
          </div>
          {error && (
            <div className="notice notice-danger mt-3" role="alert">
              <strong>{error.message}</strong>
              {ADJUST_HELP[error.code] && !error.message.includes(ADJUST_HELP[error.code]) && <span className="block mt-1">{ADJUST_HELP[error.code]}</span>}
            </div>
          )}
        </>
      )}
    </Dialog>
  );
}
