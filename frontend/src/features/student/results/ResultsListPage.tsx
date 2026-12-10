import { Link } from 'react-router';
import { EmptyState, ErrorNotice, Loading, PageHeader } from '@/components/ui';
import { formatDateTime, formatScore } from '@/lib/format';
import { studentApi, type ResultRow } from '../api';
import { useLoad } from '../hooks';

function releaseText(r: ResultRow): string {
  if (r.status === 'in_progress') return 'Not submitted';
  if (r.solutions_released) return 'Scores and solutions released';
  if (r.scores_released) return 'Scores released';
  return 'Results pending';
}

function Links({ r }: { r: ResultRow }) {
  return (
    <span className="stu-links">
      {r.status === 'in_progress' ? (
        <Link to={`/attempt/${r.attempt_id}`}>Resume<span className="sr-only"> {r.exam_title}</span></Link>
      ) : (
        <>
          <Link to={`/attempt/${r.attempt_id}/receipt`}>Receipt<span className="sr-only"> for {r.exam_title}</span></Link>
          {r.scores_released && <Link to={`/results/${r.attempt_id}`}>Result<span className="sr-only"> for {r.exam_title}</span></Link>}
          {r.solutions_released && <Link to={`/results/${r.attempt_id}/review`}>Review<span className="sr-only"> of {r.exam_title}</span></Link>}
        </>
      )}
    </span>
  );
}

export function ResultsListPage() {
  const { data, loading, message, reload } = useLoad((s) => studentApi.results(s), []);
  const rows = data?.results ?? [];
  return (
    <div className="stu-page">
      <PageHeader title="Results" description="Your attempts. Scores and solutions appear here once released." />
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
                <th scope="col">Submitted</th>
                <th scope="col">Release status</th>
                <th scope="col" className="num">Score</th>
                <th scope="col">Open</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.attempt_id}>
                  <th scope="row" className="stu-plain-th">{r.exam_title}</th>
                  <td className="tabular">{r.submitted_at ? formatDateTime(r.submitted_at) : 'Not submitted'}</td>
                  <td>{releaseText(r)}</td>
                  <td className="num">
                    {r.score ? `${formatScore(r.score.total.exact)} / ${formatScore(r.score.max.exact)}` : <span className="text-mute">Not released</span>}
                  </td>
                  <td><Links r={r} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
