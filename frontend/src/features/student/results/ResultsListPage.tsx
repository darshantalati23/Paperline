import { Link } from 'react-router';
import { EmptyState, ErrorNotice, Loading, PageHeader } from '@/components/ui';
import { formatDateTime, formatScore } from '@/lib/format';
import { studentApi, type ResultRow } from '../api';
import { useLoad } from '../hooks';
import { RANKING_TEXT, countingAttempts } from './derive';

function stateText(r: ResultRow): string {
  if (r.status === 'in_progress') return 'Not submitted';
  switch (r.result_state) {
    case 'pending_review':
      return 'Being reviewed';
    case 'not_released':
      return 'Results pending';
    default:
      if (r.solutions_released) return 'Scores and solutions released';
      return r.scores_released ? 'Scores released' : 'Results pending';
  }
}

function Links({ r }: { r: ResultRow }) {
  const scoresVisible = r.visible ? r.visible.scores : r.scores_released;
  const solutions = r.review_available ?? r.solutions_released;
  return (
    <span className="stu-links">
      {r.status === 'in_progress' ? (
        <Link to={`/attempt/${r.attempt_id}`}>Resume<span className="sr-only"> {r.exam_title}</span></Link>
      ) : (
        <>
          <Link to={`/attempt/${r.attempt_id}/receipt`}>Receipt<span className="sr-only"> for {r.exam_title}</span></Link>
          {scoresVisible && <Link to={`/results/${r.attempt_id}`}>Result<span className="sr-only"> for {r.exam_title}, attempt {r.attempt_number ?? 1}</span></Link>}
          {scoresVisible && r.result_state !== 'pending_review' && solutions && (
            <Link to={`/results/${r.attempt_id}/solutions`}>Solutions<span className="sr-only"> for {r.exam_title}, attempt {r.attempt_number ?? 1}</span></Link>
          )}
        </>
      )}
    </span>
  );
}

export function ResultsListPage() {
  const { data, loading, message, reload } = useLoad((s) => studentApi.results(s), []);
  // The ranking policy and attempt limits live on the catalogue rows; optional context only.
  const { data: catalogue } = useLoad((s) => studentApi.catalogue(s).catch(() => null), []);
  const rows = [...(data?.results ?? [])].sort(
    (a, b) => a.exam_title.localeCompare(b.exam_title) || (a.attempt_number ?? 1) - (b.attempt_number ?? 1),
  );
  const examInfo = new Map((catalogue?.exams ?? []).map((e) => [e.id, e]));
  const policies = new Map<string, 'first' | 'latest' | 'highest'>();
  for (const e of catalogue?.exams ?? []) if (e.attempts) policies.set(e.id, e.attempts.ranking);
  const { counting, undetermined } = countingAttempts(rows, policies);
  const submittedPerExam = new Map<string, number>();
  for (const r of rows) if (r.status === 'submitted') submittedPerExam.set(r.exam_id, (submittedPerExam.get(r.exam_id) ?? 0) + 1);
  const hasRetakes = [...submittedPerExam.values()].some((n) => n > 1);

  return (
    <div className="stu-page stu-wide">
      <PageHeader
        title="Results"
        description="Your attempts. Scores and solutions appear here once released."
        actions={<Link className="btn" to="/history">Performance history</Link>}
      />
      {loading && !data && <Loading label="Loading results…" />}
      {message && <ErrorNotice message={message} onRetry={reload} />}
      {data && rows.length === 0 && (
        <EmptyState title="No attempts yet" action={<Link className="btn" to="/exams">Browse examinations</Link>}>
          After you submit an examination it will be listed here.
        </EmptyState>
      )}
      {rows.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <caption className="sr-only">My attempts</caption>
            <thead>
              <tr>
                <th scope="col">Examination</th>
                <th scope="col">Attempt</th>
                <th scope="col">Submitted</th>
                <th scope="col">Release status</th>
                <th scope="col" className="num">Score</th>
                {hasRetakes && <th scope="col">Counts for ranking</th>}
                <th scope="col">Open</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const max = examInfo.get(r.exam_id)?.attempts?.max;
                const multi = (submittedPerExam.get(r.exam_id) ?? 0) > 1;
                return (
                  <tr key={r.attempt_id}>
                    <th scope="row" className="stu-plain-th">{r.exam_title}</th>
                    <td className="tabular">{r.attempt_number ?? 1}{examInfo.has(r.exam_id) ? <span className="text-mute"> of {max == null ? 'unlimited' : max}</span> : null}</td>
                    <td className="tabular">{r.submitted_at ? formatDateTime(r.submitted_at) : 'Not submitted'}</td>
                    <td>{stateText(r)}</td>
                    <td className="num">
                      {r.score ? (
                        `${formatScore(r.score.total.exact)} / ${formatScore(r.score.max.exact)}`
                      ) : r.result_state === 'pending_review' ? (
                        <span className="text-mute">Being reviewed</span>
                      ) : (
                        <span className="text-mute">Not released</span>
                      )}
                    </td>
                    {hasRetakes && (
                      <td>
                        {r.status !== 'submitted' || !multi
                          ? <span className="text-mute">{r.status === 'submitted' ? 'Only attempt' : '—'}</span>
                          : undetermined.has(r.exam_id)
                            ? <span className="text-mute">Not yet known</span>
                            : counting.has(r.attempt_id) ? <strong>Counts</strong> : <span className="text-mute">Does not count</span>}
                      </td>
                    )}
                    <td><Links r={r} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {hasRetakes && (
        <p className="mt-2 text-xs text-mute">
          {[...policies.entries()].filter(([id]) => (submittedPerExam.get(id) ?? 0) > 1).map(([id, p]) => `${examInfo.get(id)?.title}: ${RANKING_TEXT[p]}`).join(' ')}
          {' '}Ranking decides ranks and cohort figures only; every attempt keeps its own score.
        </p>
      )}
    </div>
  );
}
