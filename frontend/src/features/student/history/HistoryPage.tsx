import { Link } from 'react-router';
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { EmptyState, ErrorNotice, Loading, PageHeader } from '@/components/ui';
import { formatDateTime, formatScore } from '@/lib/format';
import type { HistoryAttempt } from '../analyticsTypes';
import { analyticsApi } from '../api';
import { useLoad } from '../hooks';
import { ChartWithTable } from '../results/ChartWithTable';
import { groupHistory, marks, percent } from '../results/derive';

export function HistoryPage() {
  const { data, loading, message, reload } = useLoad((s) => analyticsApi.history(s), []);
  const groups = data ? groupHistory(data.attempts, data.by_exam) : [];
  return (
    <div className="stu-page">
      <PageHeader
        title="Performance history"
        description="Your submitted attempts, grouped by examination."
        actions={<Link className="btn" to="/results">All results</Link>}
      />
      {loading && !data && <Loading label="Loading history…" />}
      {message && !data && <ErrorNotice message={message} onRetry={reload} />}
      {data && groups.length === 0 && (
        <EmptyState title="No submitted attempts yet" action={<Link className="btn" to="/exams">Browse examinations</Link>}>
          Once you submit an examination and its scores are released, its marks appear here.
        </EmptyState>
      )}
      {data && groups.length > 0 && (
        <>
          <div className="notice notice-info stu-notice" role="note">
            <p className="font-medium">Each examination is a different paper.</p>
            <p className="mt-1">
              {data.note}
              {data.distinct_maxima.length > 1 && (
                <> Your papers have {data.distinct_maxima.length} different maximum marks ({data.distinct_maxima.map((m) => formatScore(m)).join(', ')}), so a total from one paper cannot be set against another&apos;s. For that reason there is no combined trend line.</>
              )}
            </p>
          </div>

          {groups.map((g) => (
            <section key={g.examId} className="stu-block" aria-labelledby={`h-${g.examId}`}>
              <h2 id={`h-${g.examId}`}>{g.title}</h2>
              <div className="table-wrap">
                <table className="table">
                  <caption className="sr-only">Attempts of {g.title}</caption>
                  <thead>
                    <tr>
                      <th scope="col">Attempt</th>
                      <th scope="col">Submitted</th>
                      <th scope="col" className="num">Marks</th>
                      <th scope="col" className="num">Maximum</th>
                      <th scope="col" className="num">Share of maximum</th>
                      <th scope="col">Open</th>
                    </tr>
                  </thead>
                  <tbody>
                    {g.rows.map((r) => (
                      <tr key={r.attempt_id}>
                        <th scope="row" className="stu-plain-th">Attempt {r.attempt_number}</th>
                        <td className="tabular">{formatDateTime(r.submitted_at)}</td>
                        {r.score ? (
                          <>
                            <td className="num">{marks(r.score.marks)}</td>
                            <td className="num">{marks(r.score.max_attainable)}</td>
                            <td className="num">{percent(r.score.percent_of_max)}</td>
                          </>
                        ) : (
                          <td className="num text-mute" colSpan={3}>{r.scores_released ? 'Being reviewed' : 'Not released yet'}</td>
                        )}
                        <td>
                          {r.scores_released && r.score ? (
                            <Link to={`/results/${r.attempt_id}`}>Result<span className="sr-only"> of attempt {r.attempt_number}, {g.title}</span></Link>
                          ) : (
                            <Link to={`/attempt/${r.attempt_id}/receipt`}>Receipt<span className="sr-only"> of attempt {r.attempt_number}, {g.title}</span></Link>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <RetakeChart title={g.title} rows={g.rows} />
            </section>
          ))}
        </>
      )}
    </div>
  );
}

/** Only for retakes of the same paper; one point per attempt, never mixed with other exams. */
function RetakeChart({ title, rows }: { title: string; rows: HistoryAttempt[] }) {
  const scored = rows.filter((r) => r.score?.percent_of_max);
  if (scored.length < 2) return null;
  const maxima = new Set(scored.map((r) => r.score!.max_attainable.exact));
  return (
    <div className="mt-3">
      {maxima.size > 1 && (
        <p className="text-xs text-mute mb-1">The maximum differs between these attempts (question pools, section choice or re-marking), so compare shares of the maximum with care.</p>
      )}
      <ChartWithTable
        title="Share of the maximum by attempt"
        description={`Retakes of ${title}.`}
        chart={
          <ResponsiveContainer width="100%" height={180}>
            <LineChart data={scored.map((r) => ({ name: `Attempt ${r.attempt_number}`, pct: r.score!.percent_of_max!.value * 100 }))} margin={{ left: 0, right: 16, top: 8, bottom: 4 }}>
              <CartesianGrid stroke="#d8dcd5" />
              <XAxis dataKey="name" tick={{ fontSize: 12, fill: '#4b524f' }} />
              <YAxis domain={[0, 100]} unit="%" tick={{ fontSize: 12, fill: '#4b524f' }} width={44} />
              <Tooltip formatter={(v) => [`${formatScore(v as number)}%`, 'Share of maximum']} />
              <Line type="linear" dataKey="pct" stroke="#24483f" strokeWidth={2} dot={{ r: 3, fill: '#24483f' }} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        }
        table={
          <table className="table">
            <caption className="sr-only">Share of the maximum by attempt of {title}</caption>
            <thead><tr><th scope="col">Attempt</th><th scope="col" className="num">Share of maximum</th></tr></thead>
            <tbody>
              {scored.map((r) => (
                <tr key={r.attempt_id}><th scope="row" className="stu-plain-th">Attempt {r.attempt_number}</th><td className="num">{percent(r.score!.percent_of_max)}</td></tr>
              ))}
            </tbody>
          </table>
        }
      />
    </div>
  );
}
