import { Link } from 'react-router';
import { pluralize, formatScore } from '@/lib/format';
import type { CatalogueExam } from '../api';
import { attemptLimitText, attemptsUsedText, durationText, relativeDuration, retakeBlockedText, scheduleLines } from '../labels';

/** What the student can currently see about their results for an exam. */
function ResultAvailability({ exam }: { exam: CatalogueExam }) {
  if (!exam.attempt || exam.attempt.status !== 'submitted') return null;
  const { scores_released, solutions_released } = exam.results;
  return (
    <span className="stu-meta-item">
      {solutions_released ? 'Scores and solutions released' : scores_released ? 'Scores released' : 'Results pending'}
    </span>
  );
}

function Action({ exam }: { exam: CatalogueExam }) {
  const attempt = exam.attempt;
  if (exam.availability === 'in_progress' && attempt) {
    return (
      <Link className="btn btn-primary" to={`/attempt/${attempt.id}`} aria-label={`Resume ${exam.title}`}>
        Resume
      </Link>
    );
  }
  if (exam.availability === 'completed' && attempt) {
    const next = (exam.attempts?.used ?? attempt.number ?? 1) + 1;
    return (
      <>
        {exam.attempts?.can_retake && (
          <Link className="btn btn-primary" to={`/exams/${exam.id}`} aria-label={`Start attempt ${next} of ${exam.title}`}>
            Start attempt {next}
          </Link>
        )}
        {exam.results.scores_released ? (
          <Link className={exam.attempts?.can_retake ? 'btn' : 'btn btn-primary'} to={`/results/${attempt.id}`} aria-label={`View result for ${exam.title}`}>
            View result
          </Link>
        ) : (
          <Link className="btn" to={`/attempt/${attempt.id}/receipt`} aria-label={`View receipt for ${exam.title}`}>
            View receipt
          </Link>
        )}
      </>
    );
  }
  return (
    <Link
      className={exam.availability === 'available' ? 'btn btn-primary' : 'btn'}
      to={`/exams/${exam.id}`}
      aria-label={`View instructions for ${exam.title}`}
    >
      View instructions
    </Link>
  );
}

export function ExamRow({ exam, now }: { exam: CatalogueExam; now: number | null }) {
  const lines = scheduleLines(exam.timing_mode, exam.schedule);
  const opensAt = exam.schedule.start_from ? new Date(exam.schedule.start_from).getTime() : null;
  const closesAt = exam.schedule.start_until ?? exam.schedule.ends_at;
  const closesMs = closesAt ? new Date(closesAt).getTime() : null;

  // A single relative-time phrase for the states where it helps decisions.
  let relative: string | null = null;
  if (now != null) {
    if (exam.availability === 'upcoming' && opensAt != null) relative = `Opens in ${relativeDuration(opensAt - now)}`;
    // Only worth showing when the deadline is near; "closes in 89 days" is noise.
    else if (exam.availability === 'available' && closesMs != null && closesMs > now && closesMs - now < 2 * 86_400_000)
      relative = `${exam.schedule.start_until ? 'Start within' : 'Closes in'} ${relativeDuration(closesMs - now)}`;
  }

  return (
    <li className="stu-row">
      <div className="min-w-0">
        <h3 className="stu-row-title">
          <Link to={`/exams/${exam.id}`}>{exam.title}</Link>
        </h3>
        {exam.description && <p className="stu-row-desc">{exam.description}</p>}
        <p className="stu-meta tabular">
          <span className="stu-meta-item">{pluralize(exam.question_count, 'question')}</span>
          <span className="stu-meta-item">{formatScore(exam.max_score)} marks</span>
          <span className="stu-meta-item">{durationText(exam)}</span>
          {exam.sectional_timing && <span className="stu-meta-item">Timed by section</span>}
          <ResultAvailability exam={exam} />
          {exam.attempts && (exam.attempts.max !== 1 || exam.attempts.used > 1) && (
            <span className="stu-meta-item">Attempts: {attemptsUsedText(exam.attempts)}</span>
          )}
        </p>
        {exam.attempts && exam.availability === 'completed' && !exam.attempts.can_retake && exam.attempts.max !== 1 && exam.attempts.retake_blocked_reason && (
          <p className="stu-schedule">{retakeBlockedText(exam.attempts.retake_blocked_reason)}</p>
        )}
        {exam.attempts?.can_retake && (
          <p className="stu-schedule">You may attempt this again ({attemptLimitText(exam.attempts.max)} allowed; your {exam.attempts.ranking === 'highest' ? 'highest-scoring' : exam.attempts.ranking} attempt counts for ranking).</p>
        )}
        {lines.length > 0 && (
          <p className="stu-schedule tabular">
            {lines.map((l) => (
              <span key={l.label} className="stu-schedule-item">
                <span className="text-mute">{l.label}</span> {l.value}
              </span>
            ))}
          </p>
        )}
        {exam.availability === 'in_progress' && exam.attempt && (
          <p className="stu-schedule">Attempt in progress. Your answers are saved as you work.</p>
        )}
        {exam.availability === 'missed' && <p className="stu-schedule">The start window has passed.</p>}
        {exam.availability === 'closed' && <p className="stu-schedule">Closed by an administrator.</p>}
      </div>
      <div className="stu-row-side">
        {relative && (
          <span className="stu-relative tabular" aria-live="polite">
            {relative}
          </span>
        )}
        <Action exam={exam} />
      </div>
    </li>
  );
}

