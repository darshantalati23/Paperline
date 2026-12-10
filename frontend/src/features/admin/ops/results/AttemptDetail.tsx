import { Dialog } from '@/components/Dialog';
import { Markdown } from '@/components/Markdown';
import { ErrorNotice, Loading } from '@/components/ui';
import { formatDuration, formatScore } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { liveApi } from '../client';
import type { AttemptQuestion, ResultRow } from '../types';

const CLS_TAG: Record<string, string> = { correct: 'tag-success', partial: 'tag-info', incorrect: 'tag-danger', unanswered: '' };

/** Plain-language rendering of a response payload or answer key. */
function describe(q: AttemptQuestion, value: unknown): string {
  if (value == null) return '(no answer)';
  const labels = new Map((q.definition.options ?? []).map((o) => [o.id, o.label ?? o.id]));
  const v = value as Record<string, unknown>;
  const pick = (x: unknown) => (Array.isArray(x) ? x.map((i) => labels.get(String(i)) ?? String(i)).join(', ') : labels.get(String(x)) ?? String(x));
  if ('selected' in v) return pick(v.selected) || '(none)';
  if ('correct' in v && Object.keys(v).length <= 2) return typeof v.correct === 'boolean' ? String(v.correct) : pick(v.correct);
  if ('value' in v) return String(v.value);
  return JSON.stringify(value);
}

export function AttemptDetail({ row, onClose }: { row: ResultRow | null; onClose: () => void }) {
  const { data, error, loading, reload } = useResource(() => liveApi.attemptResult(row!.attempt_id), [row?.attempt_id], { enabled: Boolean(row) });
  return (
    <Dialog open={Boolean(row)} onClose={onClose} title={row ? `${row.student.display_name}: attempt detail` : 'Attempt detail'} width={900}>
      {loading && !data ? <Loading /> : error ? <ErrorNotice message={error} onRetry={() => void reload()} /> : data && (
        <div>
          <p>
            Score <strong className="tabular">{formatScore(data.score.total.display)} / {formatScore(data.score.max.display)}</strong> · correct {data.counts.correct}, partial {data.counts.partial}, incorrect {data.counts.incorrect}, unanswered {data.counts.unanswered}
            {data.accuracy.value && <> · accuracy {formatScore(data.accuracy.value.percent)}%</>}
            {' '}· negative marks lost {formatScore(data.negative_marks_lost.display)} · duration {formatDuration(data.attempt.duration_seconds)} · tab switches {data.violation_count}
          </p>
          {data.sections.length > 0 && (
            <div className="table-wrap mt-3">
              <table className="table ops-compact">
                <caption className="sr-only">Section totals</caption>
                <thead><tr><th scope="col">Section</th><th scope="col" className="num">Marks</th></tr></thead>
                <tbody>
                  {data.sections.map((s) => (
                    <tr key={s.id}><td>{s.title}</td><td className="num">{s.marks ? `${formatScore(s.marks.display)}${s.max_marks ? ` / ${formatScore(s.max_marks.display)}` : ''}` : '—'}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <h3 className="mt-4">Questions</h3>
          <div className="table-wrap mt-2">
            <table className="table ops-compact">
              <caption className="sr-only">Per-question results in the student's order</caption>
              <thead>
                <tr>
                  <th scope="col">#</th><th scope="col">Question</th><th scope="col">Student answered</th><th scope="col">Correct answer</th>
                  <th scope="col" className="num">Score</th><th scope="col">Result</th><th scope="col" className="num">Time</th>
                </tr>
              </thead>
              <tbody>
                {data.questions.map((q) => (
                  <tr key={q.key}>
                    <td>{q.number}</td>
                    <td>
                      <details>
                        <summary className="cursor-pointer">{q.title || `Question ${q.number}`}</summary>
                        <Markdown source={q.content_md} className="mt-1" />
                        {q.solution_md && <div className="mt-2 border-t border-line pt-2"><div className="eyebrow">Solution</div><Markdown source={q.solution_md} /></div>}
                        {q.explanation && <p className="mt-1 text-xs text-soft">Marking: {q.explanation}</p>}
                      </details>
                    </td>
                    <td>{describe(q, q.response.payload)}</td>
                    <td>{q.correct_option_labels ? q.correct_option_labels.join(', ') : describe(q, q.answer_key)}</td>
                    <td className="num">{formatScore(q.score.display)} / {formatScore(q.max_score.display)}</td>
                    <td><span className={`tag ${CLS_TAG[q.classification] ?? ''}`}>{q.classification}</span></td>
                    <td className="num">{formatDuration(q.time_spent_seconds)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </Dialog>
  );
}
