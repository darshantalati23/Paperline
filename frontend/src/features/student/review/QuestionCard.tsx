import { useState, type FormEvent } from 'react';
import { Link } from 'react-router';
import { Markdown } from '@/components/Markdown';
import { errorMessage } from '@/lib/api';
import { QUESTION_TYPE_LABELS } from '@/lib/types';
import { formatDateTime, formatScore } from '@/lib/format';
import type { AnalyticsQuestion, Appeal, AppealCategory } from '../analyticsTypes';
import { studentApi, type Review, type ReviewQuestion } from '../api';
import { CLASSIFICATION_LABEL } from '../labels';
import { APPEAL_CATEGORIES, APPEAL_STATUS_LABEL, TIME_CLASS_FALLBACK, referenceLabel, seconds } from '../results/derive';
import { CorrectAnswer, StudentAnswer } from './answers';

/**
 * One reviewed question in reading order: the question as the student saw it,
 * then their answer, the key, how it was scored, and the worked solution.
 * Every part honours the release flags: a missing field is explained, never faked.
 */
export function QuestionCard({
  attemptId,
  q,
  group,
  repeatedGroup,
  analytics,
  classLabels,
  bookmarked,
  onBookmarked,
  appeals,
  onAppealCreated,
}: {
  attemptId: string;
  q: ReviewQuestion;
  group: Review['groups'][string] | undefined;
  repeatedGroup: boolean;
  analytics?: AnalyticsQuestion;
  classLabels?: Record<string, string>;
  bookmarked: boolean;
  onBookmarked: (key: string) => void;
  appeals: Appeal[];
  onAppealCreated: (a: Appeal) => void;
}) {
  const cls = q.classification ?? analytics?.result ?? null;
  const marked = analytics?.marked_for_review ?? q.response?.marked_for_review;
  const hasScore = q.score != null && q.max_score != null;
  const dropped = q.status === 'dropped' || q.counted === false;
  return (
    <article id={`q-${q.key}`} tabIndex={-1} className="stu-q" aria-labelledby={`q-${q.key}-h`}>
      <header className="stu-q-head">
        <h3 id={`q-${q.key}-h`}>Question {q.number}</h3>
        {cls && <span className={`stu-class stu-c-${cls}`}>{CLASSIFICATION_LABEL[cls]}</span>}
        {q.status === 'error' && <span className="tag">Being checked</span>}
        {q.status === 'dropped' && <span className="tag">Removed from marking</span>}
        {q.status !== 'dropped' && q.counted === false && <span className="tag">Not counted (best-of rule)</span>}
        {marked && <span className="tag">Marked for review</span>}
        {analytics?.negative && <span className="tag">Negative marks</span>}
        {hasScore && (
          <span className="stu-q-score tabular">
            {formatScore(q.score!.exact)} <span className="text-mute">/ {formatScore(q.max_score!.exact)}</span>
            <span className="sr-only"> marks</span>
          </span>
        )}
      </header>
      <p className="stu-q-type">
        {QUESTION_TYPE_LABELS[q.type]} · {q.marking_summary}
      </p>

      <div className="stu-exam">
        {group && (
          <details className="stu-passage" open={!repeatedGroup}>
            <summary>{group.title || 'Shared passage'}</summary>
            <Markdown source={group.content_md} />
          </details>
        )}
        <Markdown source={q.content_md} />
      </div>

      {(q.response || q.answer_key) && (
        <div className="stu-answers">
          {q.response ? (
            <section aria-label="Your answer" className="stu-answer-box">
              <h4>Your answer</h4>
              <div className="stu-exam"><StudentAnswer q={q} /></div>
            </section>
          ) : (
            <p className="stu-answer-box text-sm text-soft">Your answers have not been released yet.</p>
          )}
          {q.answer_key ? (
            <section aria-label="Correct answer" className="stu-answer-box">
              <h4>Correct answer</h4>
              <div className="stu-exam"><CorrectAnswer q={q} /></div>
            </section>
          ) : (
            <p className="stu-answer-box text-sm text-soft">The answer key has not been released yet.</p>
          )}
        </div>
      )}

      <dl className="stu-q-meta tabular">
        {hasScore && <div className="stu-noprint"><dt>Awarded</dt><dd>{formatScore(q.score!.exact)} of {formatScore(q.max_score!.exact)}</dd></div>}
        {q.topics.length > 0 && <div><dt>Topics</dt><dd>{q.topics.join(', ')}</dd></div>}
        {q.difficulty && <div><dt>Difficulty</dt><dd>{q.difficulty}</dd></div>}
      </dl>

      <TimeLine q={q} a={analytics} classLabels={classLabels} />

      {dropped && q.status === 'dropped' && <p className="stu-explain">This question was removed from the marking, so it does not affect your total.</p>}
      {q.note && <p className="stu-explain">{q.note}</p>}
      {q.explanation && <p className="stu-explain"><strong>How this was scored: </strong>{q.explanation}</p>}

      {q.solution_md !== undefined &&
        (q.solution_md.trim() ? (
          <section aria-label="Solution" className="stu-solution">
            <h4>Solution</h4>
            <div className="stu-exam"><Markdown source={q.solution_md} /></div>
          </section>
        ) : (
          <p className="text-xs text-mute">No written solution was provided for this question.</p>
        ))}

      <div className="stu-q-actions stu-noprint">
        <Bookmark attemptId={attemptId} qkey={q.key} saved={bookmarked} onSaved={onBookmarked} />
        <ReportIssue attemptId={attemptId} q={q} appeals={appeals} onCreated={onAppealCreated} />
      </div>
      <AppealStatus appeals={appeals} />
    </article>
  );
}

function TimeLine({ q, a, classLabels }: { q: ReviewQuestion; a?: AnalyticsQuestion; classLabels?: Record<string, string> }) {
  if (!a) {
    return q.time_spent_seconds != null ? (
      <p className="stu-q-time tabular">
        Viewing time: {q.time_spent_seconds > 0 ? seconds(q.time_spent_seconds) : 'none recorded'}. <span className="text-mute stu-noprint">Viewing time is not solving time.</span>
      </p>
    ) : null;
  }
  const label = classLabels?.[a.time_class] ?? TIME_CLASS_FALLBACK[a.time_class] ?? a.time_class;
  return (
    <p className="stu-q-time tabular">
      <span>Viewing time {a.viewing_seconds > 0 ? seconds(a.viewing_seconds) : 'none recorded'}</span>
      {a.visits > 0 && <span> · {a.visits} visit{a.visits === 1 ? '' : 's'}{a.revisited ? ` (revisits ${seconds(a.revisit_viewing_seconds)})` : ''}</span>}
      {a.time_reference && <span> · expected {seconds(a.time_reference.seconds)} ({referenceLabel(a.time_reference.source)})</span>}
      <span> · {label}</span>
      {a.time_intensive && <span> · took much longer than expected</span>}
      <span className="text-mute stu-noprint"> Viewing time is not solving time.</span>
    </p>
  );
}

function Bookmark({ attemptId, qkey, saved, onSaved }: { attemptId: string; qkey: string; saved: boolean; onSaved: (k: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (saved) {
    return <span className="text-sm">Saved to your notebook. <Link to="/learning">Open notebook</Link></span>;
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <button
        type="button"
        className="btn btn-sm"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError(null);
          try {
            await studentApi.bookmark(attemptId, qkey);
            onSaved(qkey);
          } catch (err) {
            setError(errorMessage(err));
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? 'Saving…' : 'Save to notebook'}
      </button>
      {error && <span className="field-error" role="alert">{error}</span>}
    </span>
  );
}

function ReportIssue({ attemptId, q, appeals, onCreated }: { attemptId: string; q: ReviewQuestion; appeals: Appeal[]; onCreated: (a: Appeal) => void }) {
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState<AppealCategory>('wrong_key');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const active = appeals.some((a) => a.status === 'open' || a.status === 'under_review');
  if (active) return null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const created = await studentApi.createAppeal(attemptId, { question_key: q.key, category, message: message.trim() });
      onCreated(created);
      setOpen(false);
      setMessage('');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return <button type="button" className="btn btn-sm" onClick={() => setOpen(true)} aria-expanded="false">Report an issue</button>;
  }
  return (
    <form className="stu-appeal-form" onSubmit={submit} aria-label={`Report an issue with question ${q.number}`}>
      <p className="font-medium text-sm">Report an issue with question {q.number}</p>
      <p className="text-xs text-mute">The examiners read every report. A report does not change your marks by itself; if it is accepted, they may re-mark the paper for everyone.</p>
      <label className="field-label" htmlFor={`cat-${q.key}`}>What is wrong?</label>
      <select id={`cat-${q.key}`} className="select" value={category} onChange={(e) => setCategory(e.target.value as AppealCategory)}>
        {APPEAL_CATEGORIES.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
      </select>
      <label className="field-label" htmlFor={`msg-${q.key}`}>Explain briefly</label>
      <textarea id={`msg-${q.key}`} className="textarea" rows={4} maxLength={2000} required value={message} onChange={(e) => setMessage(e.target.value)} />
      <p className="text-xs text-mute tabular">{message.length} / 2000</p>
      {error && <p className="field-error" role="alert">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy || message.trim().length === 0}>{busy ? 'Sending…' : 'Send report'}</button>
        <button type="button" className="btn btn-sm" onClick={() => setOpen(false)}>Cancel</button>
      </div>
    </form>
  );
}

function AppealStatus({ appeals }: { appeals: Appeal[] }) {
  if (appeals.length === 0) return null;
  return (
    <ul className="stu-appeals" aria-label="Your reports for this question">
      {appeals.map((a) => (
        <li key={a.id}>
          <p className="text-sm">
            <strong>Your report:</strong> {APPEAL_STATUS_LABEL[a.status] ?? a.status}
            <span className="text-mute tabular"> · sent {formatDateTime(a.created_at)}{a.resolved_at ? `, closed ${formatDateTime(a.resolved_at)}` : ''}</span>
          </p>
          <p className="text-sm text-soft">{APPEAL_CATEGORIES.find((c) => c.id === a.category)?.label}: {a.message}</p>
          {a.admin_response && <p className="text-sm"><strong>Examiners replied:</strong> {a.admin_response}</p>}
          {a.regrade_run != null && <p className="text-xs text-mute">The paper was re-marked (grade revision {a.regrade_run}).</p>}
        </li>
      ))}
    </ul>
  );
}
