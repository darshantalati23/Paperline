import { Link } from 'react-router';
import { formatScore } from '@/lib/format';
import { analyticsApi, type AttemptResult } from '../../api';
import type { Recommendation } from '../../analyticsTypes';
import { useLoad } from '../../hooks';
import { LoadBoundary, Definition, Stat, Notice } from '../common';
import { marks, percent, seconds, TELEMETRY_LABEL } from '../derive';

export function OverviewTab({ attemptId, result }: { attemptId: string; result: AttemptResult }) {
  const ov = useLoad((s) => analyticsApi.overview(attemptId, s), [attemptId]);
  const o = ov.data;
  const rank = result.visible?.ranks !== false ? result.rank : undefined;
  return (
    <LoadBoundary loading={ov.loading} hasData={!!o} message={ov.message} apiError={ov.apiError} reload={ov.reload} what="Overview">
      {o && (
        <div>
          <section aria-labelledby="h-score" className="stu-block stu-first">
            <h2 id="h-score" className="sr-only">Score</h2>
            <div className="stu-score">
              <p className="stu-score-value tabular">
                {marks(o.score.marks)} <span className="stu-score-max">/ {marks(o.score.max_attainable)}</span>
              </p>
              <p className="text-sm text-soft tabular">
                {o.score.percent_of_max ? `${percent(o.score.percent_of_max)} of the maximum attainable marks` : 'Percentage not available'}
                {' · '}exact marks {o.score.marks.exact}
              </p>
              <Definition>{o.score.definition}</Definition>
            </div>
            {o.grading_incomplete && <Notice tone="warning" title="Part of this attempt is still being checked.">Figures may change once it is.</Notice>}
          </section>

          {o.withheld && (
            <Notice title="The detailed breakdown has not been released.">
              Only your score is shown for now. Counts, accuracy, negative marking and pace appear once the breakdown is released.
            </Notice>
          )}

          {o.counts && o.strict_accuracy && (
            <section aria-labelledby="h-counts" className="stu-block">
              <h2 id="h-counts">Questions</h2>
              <dl className="stu-stats">
                <Stat label="Attempted" note={o.counts.definitions.attempted}>{o.counts.attempted} <span className="text-mute text-sm">of {o.counts.total_questions}</span></Stat>
                <Stat label="Visited" note={o.counts.definitions.visited}>{o.counts.visited}</Stat>
                <Stat label="Skipped" note={o.counts.definitions.skipped}>{o.counts.skipped}</Stat>
                <Stat label="Never opened" note={o.counts.definitions.unvisited}>{o.counts.unvisited}</Stat>
                <Stat label="Correct">{o.counts.correct}</Stat>
                <Stat label="Partially correct">{o.counts.partial}</Stat>
                <Stat label="Incorrect">{o.counts.incorrect}</Stat>
                <Stat label="Unanswered">{o.counts.unanswered}</Stat>
              </dl>
            </section>
          )}

          {o.strict_accuracy && o.partial_credit && (
            <section aria-labelledby="h-accuracy" className="stu-block">
              <h2 id="h-accuracy">Accuracy and partial credit</h2>
              <div className="table-wrap">
                <table className="table">
                  <caption className="sr-only">Accuracy measures with their definitions</caption>
                  <thead>
                    <tr>
                      <th scope="col">Measure</th>
                      <th scope="col" className="num">Value</th>
                      <th scope="col">Definition</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <th scope="row" className="stu-plain-th">Strict accuracy</th>
                      <td className="num">{percent(o.strict_accuracy.value)}</td>
                      <td className="stu-defn-cell">{o.strict_accuracy.definition}</td>
                    </tr>
                    <tr>
                      <th scope="row" className="stu-plain-th">Any-credit rate</th>
                      <td className="num">{percent(o.partial_credit.any_credit_rate.value)}</td>
                      <td className="stu-defn-cell">{o.partial_credit.any_credit_rate.definition}</td>
                    </tr>
                    <tr>
                      <th scope="row" className="stu-plain-th">Marks efficiency</th>
                      <td className="num">{percent(o.partial_credit.marks_efficiency.value)}</td>
                      <td className="stu-defn-cell">{o.partial_credit.marks_efficiency.definition}</td>
                    </tr>
                    <tr>
                      <th scope="row" className="stu-plain-th">Partial share of positive marks</th>
                      <td className="num">{percent(o.partial_credit.partial_share_of_positive_marks.value)}</td>
                      <td className="stu-defn-cell">{o.partial_credit.partial_share_of_positive_marks.definition}</td>
                    </tr>
                    <tr>
                      <th scope="row" className="stu-plain-th">Marks from partial answers</th>
                      <td className="num">{marks(o.partial_credit.marks_from_partial)}</td>
                      <td className="stu-defn-cell">Across {o.partial_credit.partial_questions} partially correct question{o.partial_credit.partial_questions === 1 ? '' : 's'}.</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {o.negative_marking && (
            <section aria-labelledby="h-neg" className="stu-block">
              <h2 id="h-neg">Negative marking</h2>
              <dl className="stu-stats">
                <Stat label="Marks lost">{marks(o.negative_marking.marks_lost)}</Stat>
                <Stat label="Negatively marked questions">{o.negative_marking.negatively_marked_questions}</Stat>
                <Stat label="Positive marks earned">{marks(o.negative_marking.gross_positive_marks)}</Stat>
                <Stat label="Maximum attainable">{marks(o.score.max_attainable)}</Stat>
              </dl>
              <Definition>{o.negative_marking.definition}. Maximum attainable counts only the questions delivered to you that count towards your total.</Definition>
            </section>
          )}

          {o.pace && (
            <section aria-labelledby="h-pace" className="stu-block">
              <h2 id="h-pace">Pace</h2>
              <dl className="stu-stats">
                <Stat label="Marks per minute">{o.pace.marks_per_minute.value != null ? formatScore(o.pace.marks_per_minute.value) : '—'}</Stat>
                <Stat label="Active time">{seconds(Math.round(o.pace.active_minutes * 60))}</Stat>
                <Stat label="Question viewing time">{seconds(o.pace.viewing_seconds)}</Stat>
                <Stat label="Time data">{TELEMETRY_LABEL[o.pace.telemetry]}</Stat>
              </dl>
              <Definition>{o.pace.marks_per_minute.definition}. Viewing time is the time a question was open, not the time you spent solving it.</Definition>
            </section>
          )}

          {rank && (result.visible?.ranks ?? true) && <RankBlock result={result} />}
          <Recommendations attemptId={attemptId} enabled={!o.withheld} />
        </div>
      )}
    </LoadBoundary>
  );
}

function RankBlock({ result }: { result: AttemptResult }) {
  const rank = result.rank;
  if (!rank) return null;
  return (
    <section aria-labelledby="h-rank" className="stu-block">
      <h2 id="h-rank">Rank and percentile</h2>
      {rank.rank != null ? (
        <dl className="stu-stats">
          <Stat label="Rank" note="Equal scores share a rank and the next rank is skipped (1, 2, 2, 4).">
            {rank.rank} <span className="text-mute text-sm">of {rank.of}</span>
          </Stat>
          <Stat label="Percentile" note={rank.percentile_definition}>{rank.percentile != null ? formatScore(rank.percentile) : '—'}</Stat>
        </dl>
      ) : (
        <p className="text-sm text-soft">No rank for this attempt.</p>
      )}
      {rank.counts_for_ranking === false && (
        <Notice title="This attempt does not count for ranking.">
          {rank.ranking_policy === 'first' && 'Only your first attempt is ranked. '}
          {rank.ranking_policy === 'latest' && 'Only your latest attempt is ranked. '}
          {rank.ranking_policy === 'highest' && 'Only your highest-scoring attempt is ranked. '}
          The figures above show where this attempt would fall among the ranked ones.
        </Notice>
      )}
      <p className="mt-2 text-sm stu-noprint"><Link to={`/results/${result.attempt.id}/compare`}>Compare with the cohort</Link></p>
    </section>
  );
}

const SEVERITY_LABEL: Record<string, string> = { high: 'Important', medium: 'Worth a look', low: 'Minor', info: 'Note' };

function Recommendations({ attemptId, enabled }: { attemptId: string; enabled: boolean }) {
  const rec = useLoad((s) => (enabled ? analyticsApi.recommendations(attemptId, s) : Promise.resolve(null)), [attemptId, enabled]);
  if (!enabled) return null;
  if (rec.loading && !rec.data) return <p className="stu-block text-sm text-mute" role="status">Loading suggestions…</p>;
  if (rec.message && !rec.data) return null;
  const items: Recommendation[] = rec.data?.recommendations ?? [];
  return (
    <section aria-labelledby="h-rec" className="stu-block">
      <h2 id="h-rec">What to look at next</h2>
      {rec.data && <p className="text-sm text-soft mb-2">{rec.data.method}</p>}
      {items.length === 0 ? (
        <p className="text-sm text-soft">Nothing stands out in this attempt.</p>
      ) : (
        <ol className="stu-rec-list">
          {items.map((r, idx) => (
            <li key={`${r.rule}-${idx}`} className="stu-rec">
              <p className="stu-rec-title">
                {r.title} <span className="stu-rec-sev">{SEVERITY_LABEL[r.severity] ?? r.severity}</span>
              </p>
              <p className="text-sm">{r.text}</p>
              {r.question_keys.length > 0 && (
                <p className="text-sm mt-1">
                  Based on:{' '}
                  {r.question_keys.map((k, i) => (
                    <span key={k}>
                      {i > 0 && ', '}
                      <Link to={`/results/${attemptId}/solutions#q-${k}`}>Question {r.numbers[i] ?? i + 1}</Link>
                    </span>
                  ))}
                </p>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
