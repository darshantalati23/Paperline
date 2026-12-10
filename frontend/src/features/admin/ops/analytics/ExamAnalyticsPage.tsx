/** /admin/exams/:examId/analytics — score summary, section performance and item analysis. */
import { useMemo, useState } from 'react';
import { useParams } from 'react-router';
import { AdminPage } from '@/app/layouts';
import { ErrorNotice, Loading } from '@/components/ui';
import { formatDuration, formatScore, pluralize } from '@/lib/format';
import { QUESTION_TYPE_LABELS } from '@/lib/types';
import { useResource } from '@/lib/useResource';
import { ExamTabs } from '../../shared/ExamTabs';
import { analyticsApi, examApi } from '../client';
import { useDebounced } from '../shared/hooks';
import type { ItemRow } from '../types';
import { Histogram } from './Histogram';
import { ItemDrilldown } from './ItemDrilldown';
import { dec, pct } from './format';

type SortKey = 'order' | 'facility' | 'discrimination' | 'omission' | 'flags';

const FLAG_LABEL: Record<string, string> = {
  very_hard: 'Very few earned credit', very_easy: 'Almost everyone earned full credit', negative_discrimination: 'Stronger participants did worse', high_omission: 'Many left it unanswered',
};

function Discrimination({ item, min }: { item: ItemRow; min: number }) {
  const d = item.discrimination;
  if (d.available && d.value != null) return <span title={`Item-rest correlation, n = ${d.n}`}>{dec(d.value)} <span className="text-xs text-mute">(n {d.n})</span></span>;
  const short = d.n < min;
  return <span className="text-mute" title={d.reason}>unavailable{short ? ` (n = ${d.n} < ${min})` : d.reason ? ` (${d.reason.replace(/^needs /, 'needs ')})` : ''}</span>;
}

export function ExamAnalyticsPage() {
  const { examId = '' } = useParams();
  const exam = useResource(() => examApi.get(examId), [examId]);
  const [passInput, setPassInput] = useState('');
  const pass = useDebounced(passInput.trim(), 400);
  const passValid = pass === '' || (Number.isFinite(Number(pass)) && Number(pass) >= 0);
  const summary = useResource((signal) => analyticsApi.summary(examId, passValid ? pass : '', signal), [examId, passValid ? pass : '']);
  const items = useResource((signal) => analyticsApi.items(examId, signal), [examId]);
  const [sort, setSort] = useState<SortKey>('order');
  const [type, setType] = useState('');
  const [drill, setDrill] = useState<ItemRow | null>(null);

  const s = summary.data;
  const it = items.data;
  const min = it?.thresholds.item_min_n ?? 10;
  const sectionTitle = useMemo(() => new Map((s?.sections ?? []).map((x) => [x.id, x.title])), [s]);
  const rows = useMemo(() => {
    const list = (it?.items ?? []).filter((r) => !type || r.type === type);
    const val = (r: ItemRow): number => {
      switch (sort) {
        case 'facility': return r.facility ?? 2;
        case 'discrimination': return r.discrimination.available && r.discrimination.value != null ? r.discrimination.value : 2;
        case 'omission': return -(r.omission_rate?.value ?? -1);
        case 'flags': return -r.flags.length;
        default: return 0;
      }
    };
    return sort === 'order' ? list : [...list].sort((a, b) => val(a) - val(b));
  }, [it, sort, type]);
  const flagged = (it?.items ?? []).filter((r) => r.flags.length > 0).length;

  const bins = (s?.scores.distribution ?? []).map((b) => ({ label: `${formatScore(b.from.display)} to ${formatScore(b.to.display)}`, short: formatScore(b.from.display), count: b.count }));

  return (
    <>
      <ExamTabs examId={examId} title={exam.data?.title ?? 'Examination'} status={exam.data?.status} />
      <AdminPage wide>
        {summary.loading && !s ? <Loading /> : summary.error && !s ? <ErrorNotice message={summary.error} onRetry={() => void summary.reload()} /> : s && (
          <div className="ops-stack">
            {summary.error && <ErrorNotice message={summary.error} onRetry={() => void summary.reload()} />}
            <section aria-labelledby="an-summary" className="ops-block">
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div>
                  <h2 id="an-summary" className="text-lg">Score summary</h2>
                  <p className="ops-hint">Population: {s.population}. n = {s.participants}.{s.excluded_grading_errors > 0 && <> {pluralize(s.excluded_grading_errors, 'attempt')} with a grading error are excluded.</>}</p>
                </div>
                <div className="field ops-narrow-lg">
                  <label className="field-label" htmlFor="an-pass">Pass mark</label>
                  <input id="an-pass" className="input tabular" inputMode="decimal" value={passInput} onChange={(e) => setPassInput(e.target.value)} placeholder={s.scores.highest ? `0 to ${formatScore(s.scores.max_attainable_largest?.display)}` : 'marks'} aria-invalid={!passValid} />
                  <span className="field-hint">Marks, not a percentage.</span>
                </div>
              </div>
              {s.participants === 0 ? <p className="mt-3 text-sm text-soft">No submitted, graded attempt yet, so there is nothing to analyse.</p> : (
                <>
                  <dl className="ops-strip mt-3" aria-label="Score statistics">
                    <div><dt>Participants (n)</dt><dd>{s.scores.n}</dd></div>
                    <div><dt>Maximum</dt><dd>{s.scores.max_attainable_largest ? formatScore(s.scores.max_attainable_largest.display) : '—'}</dd></div>
                    <div><dt>Mean</dt><dd>{s.scores.mean ? formatScore(s.scores.mean.display) : '—'}</dd></div>
                    <div><dt>Median</dt><dd>{s.scores.median ? formatScore(s.scores.median.display) : '—'}</dd></div>
                    <div><dt>Std deviation</dt><dd>{s.scores.sd != null ? s.scores.sd.toFixed(2) : '—'}</dd></div>
                    <div><dt>Lowest</dt><dd>{s.scores.lowest ? formatScore(s.scores.lowest.display) : '—'}</dd></div>
                    <div><dt>Highest</dt><dd>{s.scores.highest ? formatScore(s.scores.highest.display) : '—'}</dd></div>
                    <div><dt>Pass rate</dt><dd>{s.pass?.pass_rate ? `${formatScore(s.pass.pass_rate.percent)}%` : '—'}</dd></div>
                  </dl>
                  <p className="ops-hint">
                    {(s.scores.sd_definition ?? 'Sample standard deviation (n - 1)').replace(/\.$/, '')}.
                    {s.pass ? <> Pass: {s.pass.passed} of {s.pass.n} scored at least {formatScore(s.pass.pass_mark.display)} marks.</> : ' Enter a pass mark to see the pass rate.'}
                    {!s.scores.same_maximum_for_all && ' Participants have different maximum marks (pools, optional sections or dropped questions), so raw marks are not strictly comparable.'}
                    {s.scores.n < 5 && ' With fewer than 5 participants these figures say little about the cohort.'}
                  </p>
                  <h3 className="mt-4">Score distribution (n = {s.scores.n})</h3>
                  <Histogram bins={bins} name="Score distribution" unit="Participants" axis="Horizontal axis: lower bound of each score range (10 equal bins)." />
                </>
              )}
            </section>

            {s.sections.length > 0 && (
              <section aria-labelledby="an-sections" className="ops-block">
                <h2 id="an-sections" className="text-lg">Section performance</h2>
                <div className="table-wrap mt-2">
                  <table className="table ops-compact">
                    <caption className="sr-only">Performance per section</caption>
                    <thead><tr><th scope="col">Section</th><th scope="col" className="num">n</th><th scope="col" className="num">Mean marks</th><th scope="col" className="num">Mean maximum</th><th scope="col">Marks ratio</th><th scope="col" className="num">Strict accuracy</th></tr></thead>
                    <tbody>
                      {s.sections.map((x) => (
                        <tr key={x.id}>
                          <td className="font-medium">{x.title}</td>
                          <td className="num">{x.participants}</td>
                          <td className="num">{x.mean_marks ? formatScore(x.mean_marks.display) : '—'}</td>
                          <td className="num">{x.mean_max ? formatScore(x.mean_max.display) : '—'}</td>
                          <td>
                            {x.mean_marks_ratio ? <><progress className="ops-progress" max={1} value={Math.max(0, x.mean_marks_ratio.value)} aria-label={`${formatScore(x.mean_marks_ratio.percent)} percent of available marks`} /> <span className="text-xs tabular">{formatScore(x.mean_marks_ratio.percent)}%</span></> : '—'}
                          </td>
                          <td className="num">{x.strict_accuracy ? `${formatScore(x.strict_accuracy.percent)}%` : '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="ops-hint">Marks ratio = mean marks / mean maximum. Strict accuracy = fully correct answers / attempted; partial credit does not count as correct.</p>
              </section>
            )}

            <section aria-labelledby="an-items" className="ops-block">
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div>
                  <h2 id="an-items" className="text-lg">Item analysis</h2>
                  {it && <p className="ops-hint">n = {it.participants} participants. Item statistics are reliable only for larger groups; discrimination needs at least {min} participants.</p>}
                </div>
                <div className="ops-row">
                  <div className="field">
                    <label className="field-label" htmlFor="an-type">Type</label>
                    <select id="an-type" className="select" value={type} onChange={(e) => setType(e.target.value)}>
                      <option value="">All types</option>
                      {Object.entries(QUESTION_TYPE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                    </select>
                  </div>
                  <div className="field">
                    <label className="field-label" htmlFor="an-sort">Order by</label>
                    <select id="an-sort" className="select" value={sort} onChange={(e) => setSort(e.target.value as SortKey)}>
                      <option value="order">Paper order</option>
                      <option value="facility">Facility, lowest first</option>
                      <option value="discrimination">Discrimination, lowest first</option>
                      <option value="omission">Omission, highest first</option>
                      <option value="flags">Review suggestions first</option>
                    </select>
                  </div>
                  <a className="btn" href={analyticsApi.itemsCsvUrl(examId)} download>Download CSV</a>
                </div>
              </div>

              {items.loading && !it ? <Loading /> : items.error && !it ? <ErrorNotice message={items.error} onRetry={() => void items.reload()} /> : it && (
                <>
                  <div className="ops-reliability mt-3">
                    <h3 className="text-base">Reliability</h3>
                    {it.reliability.available && it.reliability.alpha != null ? (
                      <p className="text-sm">{it.reliability.method === 'kr20' ? 'KR-20' : 'Cronbach’s alpha'} = <strong className="tabular">{it.reliability.alpha.toFixed(2)}</strong> over {it.reliability.items} items, n = {it.reliability.n}. Everyone received the same items.</p>
                    ) : (
                      <p className="text-sm text-soft">Not available: {it.reliability.reason ?? 'insufficient data'}.</p>
                    )}
                  </div>
                  {flagged > 0 && <p className="notice notice-info mt-3 text-sm">{pluralize(flagged, 'item')} may deserve a second look. These are statistical prompts, never a verdict that a question is defective; read the question and the response distribution before acting.</p>}
                  {rows.length === 0 ? <p className="mt-3 text-sm text-soft">No items{type ? ' of this type' : ''}.</p> : (
                    <div className="table-wrap mt-3">
                      <table className="table ops-compact ops-items-table">
                        <caption className="sr-only">Item statistics</caption>
                        <thead>
                          <tr>
                            <th scope="col">Item</th>
                            <th scope="col" className="num" title="Participants who received the item">n</th>
                            <th scope="col" className="num">Attempted</th>
                            <th scope="col" className="num">Omitted</th>
                            <th scope="col" className="num" title="Mean of max(score, 0) / maximum">Facility</th>
                            <th scope="col" className="num">Discrimination</th>
                            <th scope="col" className="num">Full credit</th>
                            <th scope="col" className="num">Partial</th>
                            <th scope="col" className="num" title="Viewing time on the question, not solving time">Viewing time (median / P90)</th>
                            <th scope="col">Review suggested</th>
                            <th scope="col"><span className="sr-only">Responses</span></th>
                          </tr>
                        </thead>
                        <tbody>
                          {rows.map((r) => (
                            <tr key={r.key}>
                              <td>
                                <div className="font-medium">{r.title}</div>
                                <div className="text-xs text-mute">{QUESTION_TYPE_LABELS[r.type]}{r.difficulty && ` · ${r.difficulty}`}{sectionTitle.get(r.section_id) && ` · ${sectionTitle.get(r.section_id)}`}</div>
                                {(r.dropped > 0 || r.not_counted > 0 || r.grading_errors > 0 || r.not_delivered > 0) && (
                                  <div className="text-xs text-mute">
                                    {r.not_delivered > 0 && `${r.not_delivered} not delivered. `}{r.dropped > 0 && `${r.dropped} dropped. `}{r.not_counted > 0 && `${r.not_counted} not counted (best-of). `}{r.grading_errors > 0 && `${r.grading_errors} grading errors.`}
                                  </div>
                                )}
                              </td>
                              <td className="num">{r.delivered}</td>
                              <td className="num">{pct(r.attempt_rate?.value)}</td>
                              <td className="num">{pct(r.omission_rate?.value)}</td>
                              <td className="num">{dec(r.facility)}</td>
                              <td className="num"><Discrimination item={r} min={min} /></td>
                              <td className="num">{pct(r.full_credit_rate?.value)}</td>
                              <td className="num">{pct(r.partial_credit_rate?.value)}</td>
                              <td className="num">{r.viewing_time.n > 0 && r.viewing_time.median_seconds != null ? <span title={`n = ${r.viewing_time.n}, source ${r.viewing_time.source}`}>{formatDuration(r.viewing_time.median_seconds)} / {formatDuration(r.viewing_time.p90_seconds)}</span> : <span className="text-mute">no data</span>}</td>
                              <td>
                                {r.flags.length === 0 ? <span className="text-mute">{r.delivered < 5 ? 'not assessed (n < 5)' : '—'}</span> : (
                                  <ul className="ops-errlist">
                                    {r.flags.map((f) => <li key={f.code}><span className="tag tag-warning">⚑ {FLAG_LABEL[f.code] ?? f.code}</span><span className="block text-xs text-soft">{f.message}</span></li>)}
                                  </ul>
                                )}
                              </td>
                              <td><button type="button" className="btn btn-sm" onClick={() => setDrill(r)} aria-label={`Responses to ${r.title}`}>Responses</button></td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                  <details className="mt-3">
                    <summary className="cursor-pointer text-sm">Definitions</summary>
                    <dl className="ops-defs">
                      {Object.entries(it.definitions).map(([k, v]) => <div key={k}><dt>{k.replace(/_/g, ' ')}</dt><dd>{v}</dd></div>)}
                    </dl>
                  </details>
                </>
              )}
            </section>
          </div>
        )}
      </AdminPage>
      <ItemDrilldown item={drill} onClose={() => setDrill(null)} />
    </>
  );
}
