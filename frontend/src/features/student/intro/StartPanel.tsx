import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { Checkbox } from '@/components/ui';
import { ApiError, errorMessage } from '@/lib/api';
import { formatDateTime } from '@/lib/format';
import { sessionStorageKey, studentApi, type ExamDetail } from '../api';
import { relativeDuration, retakeBlockedText } from '../labels';

/**
 * Acknowledgement + Start/Resume.
 *
 * The session token returned by the start endpoint is stored for the console,
 * which sends it with every attempt write. If the attempt is open in another
 * browser the server answers `requires_takeover` instead of a token and we
 * ask before taking it over.
 */
export function StartPanel({ exam, now }: { exam: ExamDetail; now: number | null }) {
  const navigate = useNavigate();
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submittedAttempt, setSubmittedAttempt] = useState<string | null>(null);
  const [takeoverNeeded, setTakeoverNeeded] = useState(false);

  const attempt = exam.attempt;
  const inProgress = attempt?.status === 'in_progress';
  const submitted = attempt?.status === 'submitted' || submittedAttempt != null;
  const attemptId = submittedAttempt ?? attempt?.id;
  // A further attempt is possible when the server says so (policy, cooldown, release rules are all enforced there).
  const retaking = submitted && exam.can_start && !submittedAttempt;
  const nextNumber = (exam.attempts?.used ?? 1) + 1;
  const startLabel = retaking ? `Start attempt ${nextNumber}` : exam.attempts && (exam.attempts.max !== 1 || exam.attempts.used > 0) ? `Start attempt ${exam.attempts.used + 1}` : 'Start examination';

  async function go(takeover: boolean) {
    setBusy(true);
    setError(null);
    try {
      const res = await studentApi.start(exam.id, takeover);
      if (res.requires_takeover || !res.session_token) {
        setTakeoverNeeded(true);
        return;
      }
      sessionStorage.setItem(sessionStorageKey(res.attempt_id), res.session_token);
      navigate(`/attempt/${res.attempt_id}`);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'already_submitted') {
        const id = (err.details as { attempt_id?: string } | undefined)?.attempt_id;
        if (id) setSubmittedAttempt(id);
      }
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (submitted && attemptId && !retaking) {
    return (
      <section className="stu-start" aria-labelledby="start-h">
        <h2 id="start-h">Already submitted</h2>
        <p className="text-sm mt-1">You have completed this examination.</p>
        {exam.attempts && exam.attempts.max !== 1 && exam.attempts.retake_blocked_reason && (
          <p className="notice notice-warning mt-2" role="status">{retakeBlockedText(exam.attempts.retake_blocked_reason)}</p>
        )}
        <div className="mt-3 flex flex-wrap gap-2">
          <Link className="btn" to={`/attempt/${attemptId}/receipt`}>View receipt</Link>
          {exam.results.scores_released && <Link className="btn btn-primary" to={`/results/${attemptId}`}>View result</Link>}
        </div>
        {error && <p className="field-error mt-2" role="alert">{error}</p>}
      </section>
    );
  }

  if (inProgress) {
    return (
      <section className="stu-start" aria-labelledby="start-h">
        <h2 id="start-h">Your attempt{attempt?.number && attempt.number > 1 ? ` ${attempt.number}` : ''} is in progress</h2>
        <p className="text-sm mt-1 text-soft">
          Your answers have been saved. The clock keeps running, so resume as soon as you can.
        </p>
        {takeoverNeeded ? (
          <div className="notice notice-warning mt-3" role="alert">
            <p className="font-medium">This attempt is open in another window or device.</p>
            <p className="mt-1">
              Continuing here ends the other session; anything it has not yet saved may be lost. Answers already saved are kept.
            </p>
            <div className="mt-2 flex gap-2">
              <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void go(true)}>
                Continue here
              </button>
              <button type="button" className="btn" onClick={() => setTakeoverNeeded(false)}>Cancel</button>
            </div>
          </div>
        ) : (
          <div className="mt-3">
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void go(false)}>
              {busy ? 'Opening…' : 'Resume attempt'}
            </button>
          </div>
        )}
        {error && <p className="field-error mt-2" role="alert">{error}</p>}
      </section>
    );
  }

  const blocked = exam.start_blocked_reason;
  const opensAt = exam.timing.start_from ? new Date(exam.timing.start_from).getTime() : null;
  return (
    <section className="stu-start" aria-labelledby="start-h">
      <h2 id="start-h">{retaking ? `Attempt ${nextNumber}${exam.attempts?.max != null ? ` of ${exam.attempts.max}` : ''}` : 'Before you begin'}</h2>
      {retaking && exam.attempts && (
        <p className="text-sm mt-1 text-soft">
          {exam.attempts.remaining != null ? `${exam.attempts.remaining} attempt${exam.attempts.remaining === 1 ? '' : 's'} remaining, including this one. ` : 'There is no limit on attempts. '}
          A new attempt may draw different questions and a different order. Your earlier attempts keep their scores.
          {attemptId && <> <Link to={exam.results.scores_released ? `/results/${attemptId}` : `/attempt/${attemptId}/receipt`}>View your previous attempt</Link>.</>}
        </p>
      )}
      {blocked && (
        <div className="notice notice-warning mt-2" role="status">
          <p className="font-medium">{blocked.message}</p>
          {blocked.code === 'not_open_yet' && opensAt != null && now != null && opensAt > now && (
            <p className="mt-1 tabular">Opens {formatDateTime(exam.timing.start_from)}, in {relativeDuration(opensAt - now)}.</p>
          )}
        </div>
      )}
      <div className="mt-3">
        <Checkbox
          checked={acknowledged}
          onChange={setAcknowledged}
          disabled={!exam.can_start}
          label="I have read these instructions and understand the timing, navigation and integrity rules."
        />
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button
          type="button"
          className="btn btn-primary"
          disabled={!exam.can_start || !acknowledged || busy}
          onClick={() => void go(false)}
        >
          {busy ? 'Starting…' : startLabel}
        </button>
        {exam.can_start && !acknowledged && <span className="text-xs text-mute">Tick the box above to enable Start.</span>}
      </div>
      {takeoverNeeded && (
        <p className="notice notice-warning mt-3" role="alert">
          An attempt already exists. Reload this page to resume it.
        </p>
      )}
      {error && (
        <p className="notice notice-danger mt-3" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
