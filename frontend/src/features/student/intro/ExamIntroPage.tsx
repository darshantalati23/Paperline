import { Link, useParams } from 'react-router';
import { ErrorNotice, Loading } from '@/components/ui';
import { Markdown } from '@/components/Markdown';
import { formatDuration, pluralize, userTimeZone } from '@/lib/format';
import { studentApi, type ExamDetail } from '../api';
import { useLoad, useServerNow } from '../hooks';
import { attemptLimitText, attemptsUsedText, durationText, retakeBlockedText, scheduleLines } from '../labels';
import { RANKING_TEXT } from '../results/derive';
import { formatDateTime } from '@/lib/format';
import { MarkingTable, SectionTable } from './SectionTable';
import { StartPanel } from './StartPanel';

const CALCULATOR_TEXT: Record<ExamDetail['calculator'], string> = {
  none: 'No calculator is provided. Bring your own working, as you would on paper.',
  basic: 'A basic on-screen calculator (arithmetic only) is available during the examination.',
  scientific: 'A scientific on-screen calculator (functions, powers, trigonometry) is available during the examination.',
};

function Policy({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="stu-policy">
      <h3>{title}</h3>
      <div className="stu-policy-body">{children}</div>
    </section>
  );
}

/** A document-like page: read top to bottom, then acknowledge and start. */
export function ExamIntroPage() {
  const { examId = '' } = useParams();
  const { data: exam, loading, message, apiError, reload } = useLoad((s) => studentApi.exam(examId, s), [examId]);
  const now = useServerNow(exam?.server_now);

  if (loading && !exam) return <Loading label="Loading instructions…" />;
  if (!exam) {
    return (
      <div className="stu-doc">
        <p className="mb-3 text-sm"><Link to="/exams">Back to examinations</Link></p>
        <ErrorNotice
          message={apiError?.status === 404 ? 'This examination could not be found.' : message ?? 'Could not load the examination.'}
          onRetry={apiError?.status === 404 ? undefined : reload}
        />
      </div>
    );
  }

  const t = exam.timing;
  const schedule = scheduleLines(t.mode, t);
  const untimed = t.mode === 'untimed';

  return (
    <article className="stu-doc" aria-labelledby="exam-title">
      <p className="mb-2 text-sm"><Link to="/exams">Back to examinations</Link></p>
      <header className="stu-doc-head">
        <h1 id="exam-title">{exam.title}</h1>
        {exam.description && <p className="mt-1 text-soft">{exam.description}</p>}
        <dl className="stu-facts tabular">
          <div><dt>Questions</dt><dd>{exam.totals.question_count}</dd></div>
          <div><dt>Total marks</dt><dd>{exam.totals.max_score_display}</dd></div>
          <div><dt>Duration</dt><dd>{durationText({ duration_seconds: t.duration_seconds, timing_mode: t.mode })}</dd></div>
          <div><dt>Sections</dt><dd>{exam.sections.length}</dd></div>
        </dl>
      </header>

      {exam.instructions_md.trim() && (
        <section aria-labelledby="h-instructions" className="stu-block">
          <h2 id="h-instructions">Instructions</h2>
          <Markdown source={exam.instructions_md} className="stu-exam-text" />
        </section>
      )}

      <section aria-labelledby="h-structure" className="stu-block">
        <h2 id="h-structure">Structure</h2>
        <p className="text-sm text-soft mb-2">
          {pluralize(exam.sections.length, 'section')}, {pluralize(exam.totals.question_count, 'question')}.
          {t.sectional && ' Each section has its own time; the table shows how long you have for each.'}
        </p>
        <SectionTable exam={exam} />
        {exam.sections.some((s) => s.instructions_md.trim()) && (
          <div className="mt-3 space-y-2">
            {exam.sections.filter((s) => s.instructions_md.trim()).map((s) => (
              <details key={s.id} className="stu-details">
                <summary>Notes for {s.title}</summary>
                <Markdown source={s.instructions_md} className="mt-2 stu-exam-text" />
              </details>
            ))}
          </div>
        )}
      </section>

      <section aria-labelledby="h-marking" className="stu-block">
        <h2 id="h-marking">Marking</h2>
        <p className="text-sm text-soft mb-2">
          Each question states its own marking when you open it. These are the distinct rules used in this paper.
        </p>
        <MarkingTable marking={exam.marking} />
      </section>

      <section aria-labelledby="h-rules" className="stu-block">
        <h2 id="h-rules">Rules for this examination</h2>

        <Policy title="Timing">
          <p>{t.explanation}</p>
          <dl className="stu-kv tabular">
            {!untimed && t.duration_seconds != null && (
              <div><dt>Duration</dt><dd>{formatDuration(t.duration_seconds)}</dd></div>
            )}
            {schedule.map((l) => (
              <div key={l.label}><dt>{l.label}</dt><dd>{l.value}</dd></div>
            ))}
          </dl>
          <p className="text-xs text-mute">Times are shown in your timezone ({userTimeZone}). The clock that counts is the server's, not your device's.</p>
          {(exam.warnings.halfway || exam.warnings.final_minutes > 0) && (
            <p className="text-sm">
              You will be reminded
              {exam.warnings.halfway && ' at the halfway point'}
              {exam.warnings.halfway && exam.warnings.final_minutes > 0 && ' and'}
              {exam.warnings.final_minutes > 0 && ` ${exam.warnings.final_minutes} minutes before the end`}.
            </p>
          )}
        </Policy>

        <Policy title="Navigation"><p>{exam.navigation.explanation}</p></Policy>

        <Policy title="Integrity">
          <p>{exam.integrity.explanation}</p>
          <ul className="stu-bullets">
            <li>
              Tab or window switches allowed: <strong className="tabular">{exam.integrity.tab_switch_limit}</strong>.{' '}
              {exam.integrity.on_exceed === 'auto_submit'
                ? 'Going over the limit submits your attempt automatically.'
                : 'Going over the limit is recorded and visible to the administrators.'}
            </li>
            <li>No camera or microphone is used, and no screen is recorded.</li>
          </ul>
        </Policy>

        {exam.attempts && (exam.attempts.max !== 1 || exam.attempts.history.length > 0) && (
          <Policy title="Attempts">
            <p>
              This examination allows {attemptLimitText(exam.attempts.max)}. {attemptsUsedText(exam.attempts)}.{' '}
              {RANKING_TEXT[exam.attempts.ranking]}
            </p>
            {exam.attempts.cooldown_minutes > 0 && (
              <p>After submitting you must wait {formatDuration(exam.attempts.cooldown_minutes * 60)} before the next attempt.</p>
            )}
            {exam.attempts.retake_blocked_reason && (exam.attempts.max !== 1 || exam.attempts.used > 0) && (
              <p className="notice notice-warning" role="status">{retakeBlockedText(exam.attempts.retake_blocked_reason)}</p>
            )}
            {exam.attempts.history.length > 0 && (
              <div className="table-wrap">
                <table className="table">
                  <caption className="sr-only">Your attempts of this examination</caption>
                  <thead><tr><th scope="col">Attempt</th><th scope="col">Started</th><th scope="col">Status</th><th scope="col">Open</th></tr></thead>
                  <tbody>
                    {exam.attempts.history.map((h) => (
                      <tr key={h.id}>
                        <th scope="row" className="stu-plain-th">Attempt {h.number}</th>
                        <td className="tabular">{formatDateTime(h.started_at)}</td>
                        <td>{h.status === 'submitted' ? `Submitted ${formatDateTime(h.submitted_at)}` : 'In progress'}</td>
                        <td>
                          {h.status === 'submitted' ? (
                            <Link to={exam.results.scores_released ? `/results/${h.id}` : `/attempt/${h.id}/receipt`}>{exam.results.scores_released ? 'Result' : 'Receipt'}<span className="sr-only"> of attempt {h.number}</span></Link>
                          ) : (
                            <Link to={`/attempt/${h.id}`}>Resume</Link>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Policy>
        )}

        <Policy title="Calculator"><p>{CALCULATOR_TEXT[exam.calculator]}</p></Policy>

        <Policy title="Saving your work">
          <p>
            Answers are saved automatically a moment after each change; the examination screen shows when saving is
            done or if it is waiting for the connection. If you lose connection, keep working: saved answers are sent
            when it returns. Your attempt is submitted when you submit it, or automatically when time ends.
          </p>
        </Policy>
      </section>

      <StartPanel exam={exam} now={now} />
    </article>
  );
}
