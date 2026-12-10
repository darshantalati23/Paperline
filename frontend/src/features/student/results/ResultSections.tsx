import { formatDuration, formatScore } from '@/lib/format';
import type { AttemptResult, Breakdown, Ratio } from '../api';

export const pct = (r: Ratio | null | undefined) => (r ? `${formatScore(r.percent)}%` : null);

/** Value or an explicit "not available" marker: never an invented number. */
export function Unavailable({ why }: { why: string }) {
  return <span className="text-mute" title={why}>Not available<span className="sr-only"> ({why})</span></span>;
}

function Stat({ label, children, note }: { label: string; children: React.ReactNode; note?: React.ReactNode }) {
  return (
    <div className="stu-stat">
      <dt>{label}</dt>
      <dd className="tabular">{children}</dd>
      {note && <p className="stu-stat-note">{note}</p>}
    </div>
  );
}

export function ScoreSummary({ result }: { result: AttemptResult }) {
  const { counts, accuracy } = result;
  return (
    <section aria-labelledby="h-score" className="stu-block">
      <h2 id="h-score" className="sr-only">Score</h2>
      <div className="stu-score">
        <p className="eyebrow">Your score</p>
        <p className="stu-score-value tabular">
          {formatScore(result.score.total.exact)}
          <span className="stu-score-max"> / {formatScore(result.score.max.exact)}</span>
        </p>
      </div>
      <dl className="stu-stats">
        <Stat label="Fully correct">{counts.correct}</Stat>
        <Stat label="Partially correct">{counts.partial}</Stat>
        <Stat label="Incorrect">{counts.incorrect}</Stat>
        <Stat label="Unanswered">{counts.unanswered}</Stat>
        <Stat label="Attempted" note={`of ${counts.total} questions (not unanswered)`}>{counts.attempted}</Stat>
        <Stat label="Accuracy" note={`Definition: ${accuracy.definition}.`}>
          {pct(accuracy.value) ?? <Unavailable why="no question was attempted" />}
        </Stat>
        <Stat label="Negative marks lost" note="Total deducted by wrong answers.">{formatScore(result.negative_marks_lost.exact)}</Stat>
        <Stat label="Time recorded">
          {result.time_spent_seconds > 0 ? formatDuration(result.time_spent_seconds) : <Unavailable why="no per-question time was recorded" />}
        </Stat>
      </dl>
    </section>
  );
}

export function CohortSection({ result }: { result: AttemptResult }) {
  const { rank, cohort } = result;
  return (
    <section aria-labelledby="h-cohort" className="stu-block">
      <h2 id="h-cohort">Rank and cohort</h2>
      {cohort.small_cohort && (
        <p className="notice notice-info mb-2" role="note">
          Small cohort: only {cohort.n} {cohort.n === 1 ? 'attempt is' : 'attempts are'} included, so rank and percentile say little about your standing.
        </p>
      )}
      {cohort.incomplete && (
        <p className="notice notice-warning mb-2" role="note">
          Results incomplete: some attempts are still in progress. Rank and cohort figures may change when they are submitted.
        </p>
      )}
      <dl className="stu-stats">
        <Stat
          label="Rank"
          note="Equal scores share a rank and the next rank is skipped (for example 1, 2, 2, 4)."
        >
          {rank.rank != null ? <>{rank.rank} <span className="text-mute text-sm">of {rank.of}</span></> : <Unavailable why="no rank for this attempt" />}
        </Stat>
        <Stat label="Percentile" note={cohort.percentile_definition ? `Definition: ${cohort.percentile_definition}.` : undefined}>
          {cohort.percentile != null ? formatScore(cohort.percentile) : <Unavailable why="no cohort data" />}
        </Stat>
        <Stat label="Participants">{cohort.n}</Stat>
        <Stat label="Mean">{cohort.mean ? formatScore(cohort.mean.exact) : <Unavailable why="no cohort data" />}</Stat>
        <Stat label="Median">{cohort.median ? formatScore(cohort.median.exact) : <Unavailable why="no cohort data" />}</Stat>
        <Stat label="Highest">{cohort.highest ? formatScore(cohort.highest.exact) : <Unavailable why="no cohort data" />}</Stat>
      </dl>
    </section>
  );
}

function BreakdownCells({ b }: { b: Breakdown }) {
  return (
    <>
      <td className="num">{formatScore(b.marks.exact)}</td>
      <td className="num">{formatScore(b.max_marks.exact)}</td>
      <td className="num">{b.counts.correct}</td>
      <td className="num">{b.attempted}</td>
      <td className="num">{pct(b.accuracy) ?? '—'}</td>
      <td className="num">{b.time_spent_seconds > 0 ? formatDuration(b.time_spent_seconds) : '—'}</td>
    </>
  );
}

const HEAD = (
  <>
    <th scope="col" className="num">Marks</th>
    <th scope="col" className="num">Max</th>
    <th scope="col" className="num">Correct</th>
    <th scope="col" className="num">Attempted</th>
    <th scope="col" className="num">Accuracy</th>
    <th scope="col" className="num">Time</th>
  </>
);

export function SectionTable({ result }: { result: AttemptResult }) {
  return (
    <section aria-labelledby="h-sections" className="stu-block">
      <h2 id="h-sections">Sections</h2>
      <div className="table-wrap">
        <table className="table">
          <caption className="sr-only">Marks, accuracy and time by section and subsection</caption>
          <thead>
            <tr><th scope="col">Section</th>{HEAD}</tr>
          </thead>
          <tbody>
            {result.sections.map((s) => (
              <SectionBlock key={s.id} section={s} />
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 text-xs text-mute">Time per section is estimated from how long each question was open; a dash means none was recorded.</p>
    </section>
  );
}

function SectionBlock({ section }: { section: AttemptResult['sections'][number] }) {
  return (
    <>
      <tr>
        <th scope="row" className="stu-plain-th">{section.title}</th>
        <BreakdownCells b={section} />
      </tr>
      {(section.subsections ?? []).map((sub) => (
        <tr key={sub.id} className="stu-sub-row">
          <th scope="row" className="stu-plain-th stu-indent">{sub.title}</th>
          <BreakdownCells b={sub} />
        </tr>
      ))}
    </>
  );
}

export function TopicTable({ result }: { result: AttemptResult }) {
  // Untagged questions arrive under "(untagged)"; with nothing else tagged there is no topic view to offer.
  const topics = result.topics;
  if (topics.length === 0 || topics.every((t) => t.topic === '(untagged)')) return null;
  return (
    <section aria-labelledby="h-topics" className="stu-block">
      <h2 id="h-topics">Topics</h2>
      <div className="table-wrap">
        <table className="table">
          <caption className="sr-only">Marks and accuracy by topic</caption>
          <thead>
            <tr><th scope="col">Topic</th>{HEAD}</tr>
          </thead>
          <tbody>
            {topics.map((t) => (
              <tr key={t.topic}>
                <th scope="row" className="stu-plain-th">{t.topic}</th>
                <BreakdownCells b={t} />
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 text-xs text-mute">A question tagged with several topics counts toward each of them, so topic marks can add up to more than your score.</p>
    </section>
  );
}
