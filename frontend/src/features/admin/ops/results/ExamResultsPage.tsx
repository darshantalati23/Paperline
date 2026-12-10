/** /admin/exams/:examId/results — release controls, statistics, distribution and the results table. */
import { useMemo, useState } from 'react';
import { Link, useParams } from 'react-router';
import { AdminPage } from '@/app/layouts';
import { ErrorNotice, Loading } from '@/components/ui';
import { formatDateTime, formatDuration, formatScore, pluralize } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { ExamTabs } from '../../shared/ExamTabs';
import { examApi, liveApi } from '../client';
import type { ResultRow } from '../types';
import { AttemptDetail } from './AttemptDetail';
import { ReleaseEditor } from './ReleaseEditor';
import { ScoreHistogram } from './ScoreHistogram';

type SortKey = 'rank' | 'student' | 'score' | 'accuracy' | 'submitted' | 'duration';
const RANKING = { first: 'first', latest: 'latest', highest: 'highest-scoring' } as const;
const RANKING_LONG = { first: 'first attempt counts', latest: 'latest attempt counts', highest: 'highest-scoring attempt counts' } as const;
const RUN_KIND: Record<string, string> = { initial: 'initial grading', retry: 'retry', regrade: 'regrade' };
const REASON: Record<string, string> = { manual: 'Student', expired: 'Time expired', forced: 'Force-submitted', integrity: 'Tab-switch limit', exam_closed: 'Exam closed' };

export function ExamResultsPage() {
  const { examId = '' } = useParams();
  const exam = useResource(() => examApi.get(examId), [examId]);
  const results = useResource((signal) => liveApi.results(examId, signal), [examId]);
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: 'rank', dir: 1 });
  const [detail, setDetail] = useState<ResultRow | null>(null);

  const rows = useMemo(() => {
    const val = (r: ResultRow): number | string => {
      switch (sort.key) {
        case 'rank': return r.rank ?? Number.MAX_SAFE_INTEGER;
        case 'student': return r.student.display_name.toLowerCase();
        case 'score': return Number(r.score.exact.includes('/') ? fractionToNumber(r.score.exact) : r.score.exact);
        case 'accuracy': return r.accuracy ? Number(r.accuracy.percent) : -1;
        case 'submitted': return r.submitted_at;
        case 'duration': return r.duration_seconds;
      }
    };
    return [...(results.data?.rows ?? [])].sort((a, b) => (val(a) < val(b) ? -sort.dir : val(a) > val(b) ? sort.dir : 0));
  }, [results.data, sort]);
  const tied = useMemo(() => {
    const count = new Map<number, number>();
    for (const r of results.data?.rows ?? []) if (r.rank != null) count.set(r.rank, (count.get(r.rank) ?? 0) + 1);
    return (rank: number | null) => rank != null && (count.get(rank) ?? 0) > 1;
  }, [results.data]);

  const e = exam.data;
  const d = results.data;
  const gradingProblems = (d?.grading_issues?.error ?? 0) + (d?.grading_issues?.pending ?? 0);
  const th = (key: SortKey, label: string, num = false) => (
    <th scope="col" className={num ? 'num' : ''} aria-sort={sort.key === key ? (sort.dir === 1 ? 'ascending' : 'descending') : 'none'}>
      <button type="button" className="ops-sort" onClick={() => setSort((s) => ({ key, dir: s.key === key ? (s.dir === 1 ? -1 : 1) : 1 }))}>
        {label}{sort.key === key ? (sort.dir === 1 ? ' ▲' : ' ▼') : ''}
      </button>
    </th>
  );

  return (
    <>
      <ExamTabs examId={examId} title={e?.title ?? 'Examination'} status={e?.status} />
      <AdminPage wide>
        {results.loading && !d ? <Loading /> : results.error ? (
          <ErrorNotice message={results.error} onRetry={() => void results.reload()} />
        ) : d && (
          <div className="ops-stack">
            {gradingProblems > 0 && (
              <div className="notice notice-danger" role="alert">
                <strong>{pluralize(gradingProblems, 'attempt')} could not be graded</strong> ({d.grading_issues?.error ?? 0} with an error, {d.grading_issues?.pending ?? 0} pending). Their scores are missing from the table and the statistics, students see “pending review”, and releases are refused until this is resolved.{' '}
                <Link to={`/admin/exams/${examId}/grading`}>Open grading and retry</Link>
              </div>
            )}
            <ReleaseEditor examId={examId} />
            {d.summary.in_progress > 0 && (
              <div className="notice notice-warning" role="status">
                {pluralize(d.summary.in_progress, 'attempt')} still in progress. These results are not final: ranks and statistics change as attempts are submitted.
              </div>
            )}
            {d.summary.small_cohort && (
              <div className="notice notice-info">Only {pluralize(d.summary.n, 'attempt')} submitted. With fewer than 5, averages, ranks and percentiles say little about the cohort.</div>
            )}
            <section aria-labelledby="stats-title" className="ops-block">
              <h2 id="stats-title" className="text-lg">Summary</h2>
              <dl className="ops-stats mt-2">
                <div><dt>Submitted</dt><dd>{d.summary.n}</dd></div>
                <div><dt>Maximum marks</dt><dd>{formatScore(d.exam.max_score.display)}</dd></div>
                <div><dt>Mean</dt><dd>{d.summary.mean ? formatScore(d.summary.mean.display) : '—'}</dd></div>
                <div><dt>Median</dt><dd>{d.summary.median ? formatScore(d.summary.median.display) : '—'}</dd></div>
                <div><dt>Highest</dt><dd>{d.summary.highest ? formatScore(d.summary.highest.display) : '—'}</dd></div>
                <div><dt>Lowest</dt><dd>{d.summary.lowest ? formatScore(d.summary.lowest.display) : '—'}</dd></div>
                <div><dt>Std deviation</dt><dd>{d.summary.std_dev != null ? formatScore(d.summary.std_dev) : '—'}</dd></div>
              </dl>
              <p className="ops-hint">
                Statistics cover the {d.summary.ranking_policy ? RANKING[d.summary.ranking_policy] : 'counted'} attempt of each student
                {d.summary.attempts_total != null && ` (${pluralize(d.summary.attempts_total, 'submitted attempt')} in total)`}.
                {d.grade_run && <> Grade revision {d.grade_run.number} ({RUN_KIND[d.grade_run.kind] ?? d.grade_run.kind}{d.grade_run.reason ? `: ${d.grade_run.reason}` : ''}).</>}
              </p>
              <h3 className="mt-4">Score distribution</h3>
              <ScoreHistogram bins={d.distribution} />
            </section>

            <section aria-labelledby="rows-title" className="ops-block">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 id="rows-title" className="text-lg">Results</h2>
                <a className="btn btn-sm" href={liveApi.csvUrl(examId)} download>Export CSV</a>
              </div>
              {rows.length === 0 ? <p className="mt-2 text-sm text-soft">No attempt has been submitted and graded yet.</p> : (
                <>
                  <p className="ops-hint">
                    Tied scores share a rank (standard competition ranking: 1, 2, 2, 4), marked =.
                    {d.summary.ranking_policy && <> Ranking policy: <strong>{RANKING_LONG[d.summary.ranking_policy]}</strong>. Attempts that do not count for ranking show “—” and are left out of ranks and statistics.</>}
                  </p>
                  <div className="table-wrap mt-2">
                    <table className="table">
                      <caption className="sr-only">Results per student</caption>
                      <thead>
                        <tr>
                          {th('rank', 'Rank', true)}{th('student', 'Student')}<th scope="col" className="num">Attempt</th>{th('score', 'Score', true)}
                          <th scope="col" className="num">Correct</th><th scope="col" className="num">Partial</th>
                          <th scope="col" className="num">Incorrect</th><th scope="col" className="num">Unanswered</th>
                          {th('accuracy', 'Accuracy', true)}{th('submitted', 'Submitted')}
                          <th scope="col">Reason</th>{th('duration', 'Duration', true)}<th scope="col" className="num">Grade rev.</th>
                          <th scope="col"><span className="sr-only">Detail</span></th>
                        </tr>
                      </thead>
                      <tbody>
                        {rows.map((r) => (
                          <tr key={r.attempt_id} className={r.counts_for_ranking === false ? 'ops-muted-row' : ''}>
                            <td className="num">{r.rank ?? '—'}{tied(r.rank) && <span title="Tied rank" aria-label="tied"> =</span>}</td>
                            <td><div className="font-medium">{r.student.display_name}</div><div className="text-xs text-mute">{r.student.username}{r.violation_count > 0 && ` · ${r.violation_count} tab switches`}</div></td>
                            <td className="num">
                              {r.attempt_number ?? 1}
                              {r.counts_for_ranking === false ? <div className="text-xs text-mute">not counted</div> : (d.summary.attempts_total ?? 0) > d.summary.n ? <div className="text-xs text-forest">counts</div> : null}
                            </td>
                            <td className="num">{formatScore(r.score.display)} / {formatScore(r.max_score.display)}</td>
                            <td className="num">{r.counts.correct}</td><td className="num">{r.counts.partial}</td>
                            <td className="num">{r.counts.incorrect}</td><td className="num">{r.counts.unanswered}</td>
                            <td className="num">{r.accuracy ? `${formatScore(r.accuracy.percent)}%` : '—'}</td>
                            <td>{formatDateTime(r.submitted_at)}</td>
                            <td>{REASON[r.submit_reason] ?? r.submit_reason}</td>
                            <td className="num">{formatDuration(r.duration_seconds)}</td>
                            <td className="num">{typeof r.grade_revision === 'object' && r.grade_revision ? r.grade_revision.number : r.grade_revision ?? '—'}</td>
                            <td><button type="button" className="btn btn-sm" onClick={() => setDetail(r)} aria-label={`Detail for ${r.student.display_name}`}>Detail</button></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </section>
          </div>
        )}
      </AdminPage>
      <AttemptDetail row={detail} onClose={() => setDetail(null)} />
    </>
  );
}

/** "-1/3" -> number, for sorting only (display always uses the API's strings). */
function fractionToNumber(text: string): number {
  const [a, b] = text.split('/').map(Number);
  return a / b;
}
