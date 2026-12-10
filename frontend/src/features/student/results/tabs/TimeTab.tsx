import { Link } from 'react-router';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from 'recharts';
import { analyticsApi, type AttemptResult } from '../../api';
import type { AnalyticsQuestion, TimeStrategy } from '../../analyticsTypes';
import { useLoad } from '../../hooks';
import { CLASSIFICATION_LABEL } from '../../labels';
import { ChartWithTable } from '../ChartWithTable';
import { Definition, LoadBoundary, Notice, Stat } from '../common';
import {
  TELEMETRY_EXPLANATION,
  TELEMETRY_LABEL,
  TIME_CLASS_FALLBACK,
  marks,
  percent,
  referenceLabel,
  seconds,
  timelineBlocks,
  versusReference,
} from '../derive';

const FOREST = '#24483f';
const SAND = '#b9bfb7';
const OCHRE = '#8a6a1f';
const AXIS = { fontSize: 12, fill: '#4b524f' };
const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`;

export function TimeTab({ attemptId, result }: { attemptId: string; result: AttemptResult }) {
  const ts = useLoad((s) => analyticsApi.timeStrategy(attemptId, s), [attemptId]);
  const qs = useLoad((s) => analyticsApi.questions(attemptId, s), [attemptId]);
  const sectionTitle = new Map(result.sections.map((s) => [s.id, s.title]));
  return (
    <LoadBoundary loading={ts.loading} hasData={!!ts.data} message={ts.message} apiError={ts.apiError} reload={ts.reload} what="Time and strategy">
      {ts.data && <TimeBody ts={ts.data} questions={qs.data?.questions ?? []} labels={qs.data?.classification_labels} sectionTitle={sectionTitle} attemptId={attemptId} />}
    </LoadBoundary>
  );
}

function TimeBody({
  ts,
  questions,
  labels,
  sectionTitle,
  attemptId,
}: {
  ts: TimeStrategy;
  questions: AnalyticsQuestion[];
  labels?: Record<string, string>;
  sectionTitle: Map<string, string>;
  attemptId: string;
}) {
  const t = ts.totals;
  const qByKey = new Map(questions.map((q) => [q.key, q]));
  const numberByKey = new Map(ts.questions.map((q) => [q.key, q.number]));
  const sectionOrder = ts.timeline.section_spans.map((s) => s.section_id);
  const blocks = timelineBlocks(ts, numberByKey, sectionOrder);
  const hasTimes = ts.questions.some((q) => q.viewing_seconds > 0);
  const label = (cls: string) => labels?.[cls] ?? TIME_CLASS_FALLBACK[cls] ?? cls;
  const hasReference = questions.some((q) => q.time_reference);
  const moveAt = new Map(ts.timeline.transitions.map((m) => [`${m.at_offset_seconds}|${m.to_question}`, m]));

  return (
    <div>
      <Notice tone="warning" title="Viewing time is not solving time.">
        These figures say how long a question was open on screen while the page was visible and online. They do not measure thinking,
        effort or how hard you worked, and a long time is not a mistake.
      </Notice>

      <section aria-labelledby="h-cov" className="stu-block">
        <h2 id="h-cov">Time data coverage</h2>
        <dl className="stu-stats">
          <Stat label="Telemetry coverage" note={TELEMETRY_EXPLANATION[ts.telemetry]}>{TELEMETRY_LABEL[ts.telemetry]}</Stat>
          <Stat label="Elapsed">{seconds(t.elapsed_seconds)}</Stat>
          <Stat label="Viewing time" note="A question open, page visible and online, no overlay.">{seconds(t.viewing_seconds)}</Stat>
          <Stat label="Uncertain time" note={ts.telemetry === 'legacy' ? 'All viewing time, because offline time cannot be observed.' : 'Offline time.'}>{seconds(t.uncertain_seconds)}</Stat>
        </dl>
        {ts.telemetry_note && <Definition>{ts.telemetry_note}</Definition>}

        <div className="table-wrap mt-3">
          <table className="table">
            <caption className="sr-only">Where the elapsed time went</caption>
            <thead><tr><th scope="col">Bucket</th><th scope="col" className="num">Time</th><th scope="col">Meaning</th></tr></thead>
            <tbody>
              {[
                ['Viewing', t.viewing_seconds, ts.definitions.viewing_seconds],
                ['Page hidden', t.hidden_seconds, ts.definitions.hidden_seconds],
                ['Offline (uncertain)', t.offline_seconds, ts.definitions.offline_seconds],
                ['Instructions open', t.instructions_seconds, 'Time the instructions overlay was open on a question.'],
                ['Calculator open', t.calculator_seconds, 'Time the calculator overlay was open on a question.'],
                ['Between questions', t.unattributed_seconds, ts.definitions.unattributed_seconds],
                ['Paused by administrator', t.paused_seconds, ts.definitions.paused_seconds],
              ].map(([name, value, text]) => (
                <tr key={name as string}>
                  <th scope="row" className="stu-plain-th">{name}</th>
                  <td className="num">{seconds(value as number)}</td>
                  <td className="stu-defn-cell">{text}</td>
                </tr>
              ))}
            </tbody>
            <tfoot><tr><th scope="row">Elapsed</th><td className="num">{seconds(t.elapsed_seconds)}</td><td>The buckets add up to this.</td></tr></tfoot>
          </table>
        </div>
        {t.unfocused_viewing_seconds > 0 && <Definition>Window was not focused for {seconds(t.unfocused_viewing_seconds)} of the viewing time (informational, not subtracted).</Definition>}
      </section>

      <section aria-labelledby="h-timeline" className="stu-block">
        <h2 id="h-timeline">Timeline</h2>
        {blocks.length === 0 ? (
          <p className="text-sm text-soft">No question visits were recorded for this attempt.</p>
        ) : (
          <>
            <div className="stu-timeline" aria-hidden="true">
              <div className="stu-timeline-bands">
                {ts.timeline.section_spans.map((s, i) => (
                  <span
                    key={`${s.section_id}-${i}`}
                    className="stu-timeline-band"
                    style={{ left: `${(s.start_offset_seconds / Math.max(1, t.elapsed_seconds)) * 100}%`, width: `${((s.end_offset_seconds - s.start_offset_seconds) / Math.max(1, t.elapsed_seconds)) * 100}%` }}
                  >
                    {sectionTitle.get(s.section_id) ?? 'Section'}
                  </span>
                ))}
              </div>
              <div className="stu-timeline-track">
                {blocks.map((b, i) => (
                  <span
                    key={`${b.key}-${b.visit}-${i}`}
                    className={`stu-timeline-block ${b.visit > 1 ? 'is-revisit' : ''}`}
                    style={{ left: `${b.leftPct}%`, width: `${b.widthPct}%` }}
                    title={`Question ${b.number}, visit ${b.visit}: ${clock(b.startSeconds)} to ${clock(b.endSeconds)}`}
                  >
                    {b.widthPct > 3 ? b.number : ''}
                  </span>
                ))}
                {ts.timeline.offline_intervals.map((o, i) => {
                  const start = (new Date(o.start).getTime() - new Date(ts.attempt.started_at).getTime()) / 1000;
                  return (
                    <span
                      key={i}
                      className="stu-timeline-offline"
                      style={{ left: `${(start / Math.max(1, t.elapsed_seconds)) * 100}%`, width: `${Math.max(0.4, (o.seconds / Math.max(1, t.elapsed_seconds)) * 100)}%` }}
                      title={`Offline for ${seconds(o.seconds)}`}
                    />
                  );
                })}
              </div>
              <div className="stu-timeline-scale tabular"><span>0:00</span><span>{clock(t.elapsed_seconds / 2)}</span><span>{clock(t.elapsed_seconds)}</span></div>
            </div>
            <p className="stu-defn">Each block is one visit to a question; lighter blocks are revisits; hatched marks are offline periods. The table below has the same information.</p>
            <details className="stu-details mt-2" open={blocks.length <= 40}>
              <summary>Timeline as a table ({blocks.length} visits)</summary>
              <div className="table-wrap mt-2">
                <table className="table">
                  <caption className="sr-only">Question visits in order, with transitions</caption>
                  <thead>
                    <tr>
                      <th scope="col">From</th><th scope="col">Question</th><th scope="col" className="num">Visit</th>
                      <th scope="col" className="num">Viewing</th><th scope="col" className="num">Hidden</th><th scope="col" className="num">Offline</th>
                      <th scope="col">Move</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ts.timeline.visits.map((v, i) => {
                      const move = moveAt.get(`${Math.round(v.offset_seconds)}|${v.question_key}`) ?? ts.timeline.transitions.find((m) => m.to_question === v.question_key && Math.abs(m.at_offset_seconds - v.offset_seconds) < 1);
                      return (
                        <tr key={`${v.question_key}-${v.visit}-${i}`}>
                          <td className="tabular">{clock(v.offset_seconds)}</td>
                          <th scope="row" className="stu-plain-th">Question {numberByKey.get(v.question_key) ?? '?'}</th>
                          <td className="num">{v.visit}</td>
                          <td className="num">{seconds(v.viewing_seconds)}</td>
                          <td className="num">{v.hidden_seconds ? seconds(v.hidden_seconds) : '—'}</td>
                          <td className="num">{v.offline_seconds ? seconds(v.offline_seconds) : '—'}</td>
                          <td>{move ? [move.section_change && 'new section', move.revisit && 'revisit'].filter(Boolean).join(', ') || 'next question' : 'start'}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </details>
          </>
        )}
      </section>

      <section aria-labelledby="h-qtime" className="stu-block">
        <h2 id="h-qtime">Viewing time per question</h2>
        {!hasTimes ? (
          <Notice>Per-question time was not recorded for this attempt.</Notice>
        ) : (
          <>
            <ChartWithTable
              title="Viewing time by question"
              description={hasReference ? 'First visit and revisits, with the expected time marked where one exists.' : 'First visit and revisits. No reference time exists for these questions.'}
              chart={
                <ResponsiveContainer width="100%" height={280}>
                  <ComposedChart
                    data={ts.questions.map((q) => ({
                      name: `Q${q.number}`,
                      first: q.first_visit_viewing_seconds,
                      revisit: q.revisit_viewing_seconds,
                      reference: qByKey.get(q.key)?.time_reference?.seconds ?? null,
                    }))}
                    margin={{ left: 0, right: 12, top: 8, bottom: 4 }}
                  >
                    <CartesianGrid vertical={false} stroke="#d8dcd5" />
                    <XAxis dataKey="name" tick={AXIS} interval="preserveStartEnd" />
                    <YAxis tick={AXIS} unit=" s" width={52} />
                    <Tooltip />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    <Bar dataKey="first" name="First visit" stackId="t" fill={FOREST} isAnimationActive={false} />
                    <Bar dataKey="revisit" name="Revisits" stackId="t" fill={SAND} isAnimationActive={false} />
                    {hasReference && <Line dataKey="reference" name="Expected time" stroke="none" dot={{ r: 4, fill: OCHRE, stroke: OCHRE }} isAnimationActive={false} connectNulls={false} />}
                  </ComposedChart>
                </ResponsiveContainer>
              }
              table={<QuestionTimeTable ts={ts} qByKey={qByKey} label={label} attemptId={attemptId} />}
            />
            <Definition>
              Expected time is the setter&apos;s estimate when there is one; otherwise the median viewing time of fully correct participants when at least 5 exist and cohort figures are released.
              Classifications compare your viewing time with that reference and never judge effort.
            </Definition>
          </>
        )}
      </section>

      {hasTimes && (
        <section aria-labelledby="h-speed" className="stu-block">
          <h2 id="h-speed">Speed and correctness</h2>
          <div className="stu-charts">
            <ChartWithTable
              title="Viewing time against marks earned"
              description="Each point is one question: marks earned as a share of its maximum, against viewing time."
              chart={
                <ResponsiveContainer width="100%" height={260}>
                  <ScatterChart margin={{ left: 0, right: 16, top: 8, bottom: 8 }}>
                    <CartesianGrid stroke="#d8dcd5" />
                    <XAxis type="number" dataKey="x" name="Viewing time" unit=" s" tick={AXIS} />
                    <YAxis type="number" dataKey="y" name="Marks earned" unit="%" tick={AXIS} domain={[(min: number) => Math.min(0, Math.floor(min / 25) * 25), 100]} width={44} />
                    <ZAxis range={[60, 60]} />
                    <Tooltip cursor={{ strokeDasharray: '3 3' }} formatter={(v, n) => [v as number, n as string]} labelFormatter={() => ''} />
                    <Scatter
                      data={ts.speed_vs_correctness.filter((p) => p.score_ratio != null).map((p) => ({ x: p.viewing_seconds, y: Math.round((p.score_ratio ?? 0) * 100), n: p.number }))}
                      fill={FOREST}
                      isAnimationActive={false}
                    />
                  </ScatterChart>
                </ResponsiveContainer>
              }
              table={
                <table className="table">
                  <caption className="sr-only">Viewing time and marks earned per question</caption>
                  <thead><tr><th scope="col">Question</th><th scope="col" className="num">Viewing time</th><th scope="col" className="num">Marks</th><th scope="col" className="num">Share of maximum</th><th scope="col">Result</th></tr></thead>
                  <tbody>
                    {ts.speed_vs_correctness.map((p) => (
                      <tr key={p.key}>
                        <th scope="row" className="stu-plain-th">Question {p.number}</th>
                        <td className="num">{seconds(p.viewing_seconds)}</td>
                        <td className="num">{marks(p.score)} / {marks(p.max_score)}</td>
                        <td className="num">{p.score_ratio != null ? `${Math.round(p.score_ratio * 100)}%` : '—'}</td>
                        <td>{CLASSIFICATION_LABEL[p.result as keyof typeof CLASSIFICATION_LABEL] ?? p.result}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              }
            />
            <DistributionChart ts={ts} />
          </div>
        </section>
      )}

      <section aria-labelledby="h-halves" className="stu-block">
        <h2 id="h-halves">Early and late halves</h2>
        <div className="table-wrap">
          <table className="table">
            <caption className="sr-only">Early half against late half of the attempt</caption>
            <thead>
              <tr><th scope="col">Half</th><th scope="col" className="num">Answered</th><th scope="col" className="num">Fully correct</th><th scope="col" className="num">Strict accuracy</th><th scope="col" className="num">Marks / maximum of those</th><th scope="col" className="num">Viewing time</th></tr>
            </thead>
            <tbody>
              {(['early', 'late'] as const).map((h) => {
                const row = ts.halves[h];
                return (
                  <tr key={h}>
                    <th scope="row" className="stu-plain-th">{h === 'early' ? 'First half' : 'Second half'}</th>
                    <td className="num">{row.answered}</td>
                    <td className="num">{row.correct}</td>
                    <td className="num">{row.answered > 0 ? `${percent(row.accuracy)} (${row.correct} of ${row.answered})` : '—'}</td>
                    <td className="num">{marks(row.marks)} / {marks(row.max)}</td>
                    <td className="num">{seconds(row.viewing_seconds)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <Definition>{ts.halves.definition}</Definition>
      </section>

      <ProgressionChart ts={ts} />
      <FlagsAndChanges attemptId={attemptId} />
    </div>
  );
}

function QuestionTimeTable({
  ts,
  qByKey,
  label,
  attemptId,
}: {
  ts: TimeStrategy;
  qByKey: Map<string, AnalyticsQuestion>;
  label: (c: string) => string;
  attemptId: string;
}) {
  return (
    <table className="table">
      <caption className="sr-only">Viewing time per question against the expected time</caption>
      <thead>
        <tr>
          <th scope="col">Question</th><th scope="col" className="num">Visits</th><th scope="col" className="num">First visit</th><th scope="col" className="num">Revisits</th>
          <th scope="col" className="num">Total</th><th scope="col" className="num">Expected</th><th scope="col">Against expected</th><th scope="col">Reading</th>
        </tr>
      </thead>
      <tbody>
        {ts.questions.map((q) => {
          const ref = qByKey.get(q.key)?.time_reference;
          return (
            <tr key={q.key}>
              <th scope="row" className="stu-plain-th">
                <Link to={`/results/${attemptId}/solutions#q-${q.key}`}>Question {q.number}</Link>
              </th>
              <td className="num">{q.visits}</td>
              <td className="num">{seconds(q.first_visit_viewing_seconds)}</td>
              <td className="num">{q.revisit_viewing_seconds ? seconds(q.revisit_viewing_seconds) : '—'}</td>
              <td className="num">{seconds(q.viewing_seconds)}</td>
              <td className="num">{ref ? `${seconds(ref.seconds)}` : '—'}{ref && <span className="sr-only"> ({referenceLabel(ref.source)})</span>}</td>
              <td>{ref ? versusReference(q.viewing_seconds, ref.seconds) : 'no reference'}</td>
              <td>{label(q.time_class)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function DistributionChart({ ts }: { ts: TimeStrategy }) {
  const d = ts.time_distribution;
  return (
    <ChartWithTable
      title="How viewing time was spread"
      description={`Questions by viewing time. Median ${seconds(d.median_seconds)}, 90th percentile ${seconds(d.p90_seconds)}.`}
      chart={
        <ResponsiveContainer width="100%" height={260}>
          <BarChart data={d.bins.map((b) => ({ name: b.label, count: b.count }))} margin={{ left: 0, right: 12, top: 8, bottom: 4 }}>
            <CartesianGrid vertical={false} stroke="#d8dcd5" />
            <XAxis dataKey="name" tick={AXIS} label={{ value: 'seconds on a question', position: 'insideBottom', offset: -2, fontSize: 11, fill: '#4b524f' }} height={40} />
            <YAxis allowDecimals={false} tick={AXIS} width={32} />
            <Tooltip formatter={(v) => [`${v} question${v === 1 ? '' : 's'}`, 'Count']} />
            <Bar dataKey="count" fill={FOREST} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      }
      table={
        <>
          <table className="table">
            <caption className="sr-only">Number of questions by viewing time range</caption>
            <thead><tr><th scope="col">Viewing time (seconds)</th><th scope="col" className="num">Questions</th></tr></thead>
            <tbody>{d.bins.map((b) => <tr key={b.label}><th scope="row" className="stu-plain-th">{b.label}</th><td className="num">{b.count}</td></tr>)}</tbody>
            <tfoot><tr><th scope="row">Median / P90</th><td className="num">{seconds(d.median_seconds)} / {seconds(d.p90_seconds)}</td></tr></tfoot>
          </table>
          <p className="stu-defn">{d.p90_definition}</p>
        </>
      }
    />
  );
}

function ProgressionChart({ ts }: { ts: TimeStrategy }) {
  const p = ts.progression;
  if (p.points.length === 0) return null;
  return (
    <section aria-labelledby="h-prog" className="stu-block">
      <h2 id="h-prog">Cumulative score progression</h2>
      <ChartWithTable
        title="Marks banked over the attempt"
        description="Each question's final score is credited when its final answer was saved."
        chart={
          <ResponsiveContainer width="100%" height={260}>
            <LineChart data={p.points.map((pt) => ({ minutes: Math.round((pt.offset_seconds / 60) * 10) / 10, marks: pt.cumulative.value, n: pt.number }))} margin={{ left: 0, right: 16, top: 8, bottom: 4 }}>
              <CartesianGrid stroke="#d8dcd5" />
              <XAxis type="number" dataKey="minutes" unit=" min" tick={AXIS} domain={[0, 'auto']} />
              <YAxis tick={AXIS} width={40} />
              <Tooltip formatter={(v) => [v as number, 'Cumulative marks']} labelFormatter={(l) => `${l} min`} />
              <Line type="stepAfter" dataKey="marks" stroke={FOREST} strokeWidth={2} dot={{ r: 3, fill: FOREST }} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        }
        table={
          <table className="table">
            <caption className="sr-only">Marks credited over time</caption>
            <thead><tr><th scope="col">Answer saved at</th><th scope="col">Question</th><th scope="col" className="num">Credited</th><th scope="col" className="num">Cumulative</th></tr></thead>
            <tbody>
              {p.points.map((pt) => (
                <tr key={pt.question_key}>
                  <td className="tabular">{clock(pt.offset_seconds)}</td>
                  <th scope="row" className="stu-plain-th">Question {pt.number}</th>
                  <td className="num">{marks(pt.credited)}</td>
                  <td className="num">{marks(pt.cumulative)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        }
      />
      <Definition>{p.definition}</Definition>
      {p.uncredited_question_keys.length > 0 && <Definition>{p.uncredited_question_keys.length} question(s) without a saved answer are not plotted.</Definition>}
    </section>
  );
}

function FlagsAndChanges({ attemptId }: { attemptId: string }) {
  const flags = useLoad((s) => analyticsApi.reviewFlags(attemptId, s), [attemptId]);
  const changes = useLoad((s) => analyticsApi.responseChanges(attemptId, s), [attemptId]);
  const f = flags.data;
  const c = changes.data;
  return (
    <>
      <section aria-labelledby="h-flags" className="stu-block">
        <h2 id="h-flags">Questions marked for review</h2>
        {flags.loading && !f && <p className="text-sm text-mute" role="status">Loading…</p>}
        {!f && !flags.loading && <p className="text-sm text-soft">Not available: {flags.message ?? 'this part has not been released.'}</p>}
        {f && (f.marked_count === 0 ? (
          <p className="text-sm text-soft">You did not leave any question marked for review.</p>
        ) : (
          <>
            <div className="table-wrap">
              <table className="table">
                <caption className="sr-only">Outcome of questions you marked for review</caption>
                <thead><tr><th scope="col">Group</th><th scope="col" className="num">Questions</th><th scope="col" className="num">Fully correct</th><th scope="col" className="num">Strict accuracy</th></tr></thead>
                <tbody>
                  <tr>
                    <th scope="row" className="stu-plain-th">Marked for review</th>
                    <td className="num">{f.marked_count}</td>
                    <td className="num">{f.outcomes.correct}</td>
                    <td className="num">{percent(f.strict_accuracy_marked)}</td>
                  </tr>
                  <tr>
                    <th scope="row" className="stu-plain-th">Not marked</th>
                    <td className="num" colSpan={2}>(attempted questions only)</td>
                    <td className="num">{percent(f.strict_accuracy_unmarked)}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <ul className="stu-bullets mt-2 text-sm">
              {f.questions.map((q) => (
                <li key={q.key} className="tabular">
                  <Link to={`/results/${attemptId}/solutions#q-${q.key}`}>Question {q.number}</Link>: {CLASSIFICATION_LABEL[q.result as keyof typeof CLASSIFICATION_LABEL] ?? q.result}, {marks(q.score)} of {marks(q.max_score)}; flag changed {q.flag_changes} time{q.flag_changes === 1 ? '' : 's'}
                </li>
              ))}
            </ul>
            <Definition>{f.definition}</Definition>
          </>
        ))}
      </section>

      <section aria-labelledby="h-changes" className="stu-block">
        <h2 id="h-changes">Changing your answers</h2>
        {changes.loading && !c && <p className="text-sm text-mute" role="status">Loading…</p>}
        {!c && !changes.loading && <p className="text-sm text-soft">Not available: {changes.message ?? 'this part has not been released.'}</p>}
        {c && (c.questions_changed === 0 ? (
          <p className="text-sm text-soft">No question had its answer changed after the first save.</p>
        ) : (
          <>
            {c.unavailable_questions === c.questions_changed && (
              <Notice title="Unavailable for this attempt.">
                The impact of changing answers cannot be worked out because the earlier answers were not logged. {c.note}
              </Notice>
            )}
            <p className="text-sm tabular">
              {c.questions_changed} question{c.questions_changed === 1 ? '' : 's'} had saved answers changed
              {c.unavailable_questions > 0 && c.unavailable_questions < c.questions_changed ? `; history is unavailable for ${c.unavailable_questions} of them` : ''}.
            </p>
            {c.transitions && Object.keys(c.transitions).length > 0 && (
              <div className="table-wrap mt-2">
                <table className="table">
                  <caption className="sr-only">Result of first saved answer against final answer</caption>
                  <thead><tr><th scope="col">First answer to final answer</th><th scope="col" className="num">Questions</th></tr></thead>
                  <tbody>{Object.entries(c.transitions).map(([k, n]) => <tr key={k}><th scope="row" className="stu-plain-th">{k.replace('->', ' to ')}</th><td className="num">{n}</td></tr>)}</tbody>
                  {c.net_marks_from_changes && <tfoot><tr><th scope="row">Net marks from changing answers</th><td className="num">{marks(c.net_marks_from_changes)}</td></tr></tfoot>}
                </table>
              </div>
            )}
            {c.withheld && <Definition>Answer correctness is hidden until the answers are released, so the effect of changes cannot be shown yet.</Definition>}
            {c.net_marks_definition && <Definition>{c.net_marks_definition}</Definition>}
          </>
        ))}
      </section>
    </>
  );
}
