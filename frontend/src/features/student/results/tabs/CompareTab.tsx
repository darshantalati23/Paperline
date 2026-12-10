import { analyticsApi, type AttemptResult } from '../../api';
import type { Compare, CompareSection } from '../../analyticsTypes';
import { useLoad } from '../../hooks';
import { Definition, LoadBoundary, Notice, Stat } from '../common';
import { marks, percent, seconds } from '../derive';

export function CompareTab({ attemptId, result }: { attemptId: string; result: AttemptResult }) {
  const cmp = useLoad((s) => analyticsApi.compare(attemptId, s), [attemptId]);
  return (
    <LoadBoundary loading={cmp.loading} hasData={!!cmp.data} message={cmp.message} apiError={cmp.apiError} reload={cmp.reload} what="Comparison">
      {cmp.data && <CompareBody c={cmp.data} result={result} />}
    </LoadBoundary>
  );
}

function CompareBody({ c, result }: { c: Compare; result: AttemptResult }) {
  const policy = result.rank?.ranking_policy;
  return (
    <div>
      <p className="text-sm text-soft">
        Only aggregates are shown. You will never see another person&apos;s name, answers or individual score, and the lowest and highest scores are not shown.
      </p>

      {!c.this_attempt_is_ranked && (
        <Notice title="This attempt does not count for ranking.">
          {policy === 'first' && 'The exam ranks first attempts only. '}
          {policy === 'latest' && 'The exam ranks latest attempts only. '}
          {policy === 'highest' && 'The exam ranks highest-scoring attempts only. '}
          The cohort is made of one counted attempt per student, plus this attempt, so you can still see where it falls.
        </Notice>
      )}

      {!c.completeness.complete && (
        <Notice tone="warning" title={c.provisional ? 'Provisional: these figures may still change.' : 'These figures may still change.'}>
          <ul className="stu-bullets">{c.completeness.reasons.map((r) => <li key={r.code}>{r.message}</li>)}</ul>
        </Notice>
      )}

      {!c.available ? (
        <Notice title="There is not enough data to compare yet.">
          {c.reason} To protect everyone&apos;s privacy, no cohort figure is shown for small groups.
        </Notice>
      ) : (
        <>
          <section aria-labelledby="h-cmp" className="stu-block">
            <h2 id="h-cmp">Your place in the cohort</h2>
            <dl className="stu-stats">
              <Stat label="Your marks">{marks(c.your_marks)}</Stat>
              <Stat label="Participants">{c.participants}</Stat>
              {c.rank && (
                <>
                  <Stat label="Rank" note="Standard competition ranking: equal scores share a rank and the next rank is skipped (1, 2, 2, 4).">
                    {c.rank.rank} <span className="text-mute text-sm">of {c.rank.of}</span>
                  </Stat>
                  <Stat label="Percentile" note={String(c.rules.percentile)}>{percent(c.rank.percentile)}</Stat>
                  <Stat label="Scored lower than you">{percent(c.rank.beaten_percent)}</Stat>
                  <Stat label="Tied with you">{c.rank.tied_with} other{c.rank.tied_with === 1 ? '' : 's'}</Stat>
                </>
              )}
              {c.marks && (
                <>
                  <Stat label="Cohort mean">{marks(c.marks.mean)}</Stat>
                  <Stat label="Cohort median">{marks(c.marks.median)}</Stat>
                  <Stat label="Difference from mean">{c.marks.difference_from_mean.value > 0 ? '+' : ''}{marks(c.marks.difference_from_mean)}</Stat>
                  {c.marks.top10.available === false ? (
                    <Stat label="Top 10%" note={c.marks.top10.reason}>Not shown</Stat>
                  ) : (
                    <Stat label="Top 10% threshold" note={c.marks.top10.definition}>
                      {marks(c.marks.top10.threshold)} <span className="text-mute text-sm">(mean of group {marks(c.marks.top10.mean_of_top_group)}, {c.marks.top10.group_size} people)</span>
                    </Stat>
                  )}
                </>
              )}
            </dl>
            {c.withheld && (
              <Definition>
                {c.rank
                  ? 'Cohort averages have not been released, so only your rank and percentile are shown.'
                  : 'Neither the cohort averages nor the ranks are available.'}
              </Definition>
            )}
            {!c.rank && c.marks && <Definition>Rank and percentile have not been released.</Definition>}
          </section>

          {c.sections && c.sections.length > 0 && (
            <section aria-labelledby="h-cmp-sec" className="stu-block">
              <h2 id="h-cmp-sec">Sections against the cohort</h2>
              <SectionCompare sections={c.sections} />
              <Definition>
                A section row is hidden when fewer than 5 participants had that part. Cohort accuracy pools every participant&apos;s answers (total correct out of total attempted).
                Time is viewing time, {c.time_basis ?? 'from the recorded question visits'}; it is not solving time.
              </Definition>
            </section>
          )}
          <Definition>{String(c.rules.cohort)}.</Definition>
        </>
      )}
    </div>
  );
}

function SectionCompare({ sections }: { sections: CompareSection[] }) {
  const rows = sections.flatMap((s) => [{ s, sub: false }, ...(s.subsections ?? []).map((u) => ({ s: u, sub: true }))]);
  return (
    <div className="table-wrap">
      <table className="table">
        <caption className="sr-only">Your section results against the cohort</caption>
        <thead>
          <tr>
            <th scope="col">Section</th>
            <th scope="col" className="num">Your marks</th><th scope="col" className="num">Cohort mean</th><th scope="col" className="num">Cohort median</th>
            <th scope="col" className="num">Your accuracy</th><th scope="col" className="num">Cohort accuracy</th>
            <th scope="col" className="num">Your time</th><th scope="col" className="num">Cohort median time</th>
            <th scope="col" className="num">People</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ s, sub }) => (
            <tr key={s.id} className={sub ? 'stu-sub-row' : undefined}>
              <th scope="row" className={`stu-plain-th ${sub ? 'stu-indent' : ''}`}>{s.title}</th>
              <td className="num">{marks(s.your_marks)}</td>
              {s.cohort.available ? (
                <>
                  <td className="num">{marks(s.cohort.mean_marks)}</td>
                  <td className="num">{marks(s.cohort.median_marks)}</td>
                  <td className="num">{percent(s.your_strict_accuracy)}</td>
                  <td className="num">{percent(s.cohort.strict_accuracy)}</td>
                  <td className="num">{seconds(s.your_viewing_seconds)}</td>
                  <td className="num">{seconds(s.cohort.median_viewing_seconds)}</td>
                </>
              ) : (
                <>
                  <td className="num text-mute" colSpan={2}>Not shown: fewer than 5 people</td>
                  <td className="num">{percent(s.your_strict_accuracy)}</td>
                  <td className="num text-mute">—</td>
                  <td className="num">{seconds(s.your_viewing_seconds)}</td>
                  <td className="num text-mute">—</td>
                </>
              )}
              <td className="num">{s.cohort.participants}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
