import { Markdown } from '@/components/Markdown';
import { QUESTION_TYPE_LABELS } from '@/lib/types';
import { formatDuration, formatScore } from '@/lib/format';
import type { Review, ReviewQuestion } from '../api';
import { CLASSIFICATION_LABEL } from '../labels';
import { CorrectAnswer, StudentAnswer } from './answers';

/**
 * One reviewed question in reading order: the question as the student saw it,
 * then their answer, the key, how it was scored, and the worked solution.
 */
export function QuestionCard({
  q,
  group,
  repeatedGroup,
}: {
  q: ReviewQuestion;
  group: Review['groups'][string] | undefined;
  repeatedGroup: boolean;
}) {
  return (
    <article id={`q-${q.key}`} tabIndex={-1} className="stu-q" aria-labelledby={`q-${q.key}-h`}>
      <header className="stu-q-head">
        <h3 id={`q-${q.key}-h`}>Question {q.number}</h3>
        <span className={`stu-class stu-c-${q.classification}`}>{CLASSIFICATION_LABEL[q.classification]}</span>
        {q.response.marked_for_review && <span className="tag">Marked for review</span>}
        <span className="stu-q-score tabular">
          {formatScore(q.score.exact)} <span className="text-mute">/ {formatScore(q.max_score.exact)}</span>
          <span className="sr-only"> marks</span>
        </span>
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

      <div className="stu-answers">
        <section aria-label="Your answer" className="stu-answer-box">
          <h4>Your answer</h4>
          <div className="stu-exam"><StudentAnswer q={q} /></div>
        </section>
        <section aria-label="Correct answer" className="stu-answer-box">
          <h4>Correct answer</h4>
          <div className="stu-exam"><CorrectAnswer q={q} /></div>
        </section>
      </div>

      <dl className="stu-q-meta tabular">
        <div><dt>Awarded</dt><dd>{formatScore(q.score.exact)} of {formatScore(q.max_score.exact)}</dd></div>
        <div>
          <dt>Time spent (estimated)</dt>
          <dd>{q.time_spent_seconds > 0 ? formatDuration(q.time_spent_seconds) : 'None recorded'}</dd>
        </div>
        {q.topics.length > 0 && <div><dt>Topics</dt><dd>{q.topics.join(', ')}</dd></div>}
      </dl>

      {q.explanation && (
        <p className="stu-explain"><strong>How this was scored: </strong>{q.explanation}</p>
      )}

      {q.solution_md.trim() ? (
        <section aria-label="Solution" className="stu-solution">
          <h4>Solution</h4>
          <div className="stu-exam"><Markdown source={q.solution_md} /></div>
        </section>
      ) : (
        <p className="text-xs text-mute">No written solution was provided for this question.</p>
      )}
    </article>
  );
}
