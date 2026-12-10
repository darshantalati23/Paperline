/**
 * Panels that separate what students see from what stays private, plus the precedence display
 * ("fires for N of M selections") and worked examples drawn from the scoring table.
 */
import { formatScore } from '@/lib/format';
import type { PolicyCheck, RuleStats, TruthRowV2 } from './policyTypes';

export function VisibilityTag({ kind }: { kind: 'student' | 'private' }) {
  return kind === 'student' ? (
    <span className="tag tag-success">Visible to students</span>
  ) : (
    <span className="tag tag-warning">Private: staff only</span>
  );
}

/** The student-safe marking line, exactly as `marking_summary` returns it. */
export function StudentSeesPanel({ summary }: { summary: string }) {
  if (!summary) return null;
  return (
    <section className="ops-block pb-student" aria-labelledby="pb-student-title">
      <h3 id="pb-student-title">What students see <VisibilityTag kind="student" /></h3>
      <p className="mt-1"><q>{summary}</q></p>
      <p className="ops-hint">
        Shown beside the question. It never lists option weights, combination tables, tiers, groups or rules that name options.
      </p>
    </section>
  );
}

/** Plain-language description of the full policy, including the answer-dependent parts. */
export function StaffExplanationPanel({ text }: { text: string }) {
  if (!text) return null;
  return (
    <section className="ops-block pb-private" aria-labelledby="pb-private-title">
      <h3 id="pb-private-title">How this policy marks <VisibilityTag kind="private" /></h3>
      <p className="pb-prose" data-testid="admin-explanation">{text}</p>
      <p className="ops-hint">Describes everything, including the parts that depend on the answer key. Students never receive this text.</p>
    </section>
  );
}

function pickExamples(rows: TruthRowV2[]): { label: string; row: TruthRowV2 }[] {
  const out: { label: string; row: TruthRowV2 }[] = [];
  const seen = new Set<TruthRowV2>();
  const add = (label: string, row: TruthRowV2 | undefined) => {
    if (row && !seen.has(row)) {
      seen.add(row);
      out.push({ label, row });
    }
  };
  add('Fully correct', rows.find((r) => r.classification === 'correct'));
  const partials = rows.filter((r) => r.classification === 'partial');
  add('Partly correct', partials[0]);
  add('Partly correct', partials[partials.length - 1]);
  const value = (score: string) => {
    const [n, d] = score.split('/');
    return Number(n) / (d ? Number(d) : 1);
  };
  const wrong = [...rows.filter((r) => r.classification === 'incorrect')].sort((a, b) => value(a.score) - value(b.score));
  add('Worst case', wrong[0]);
  add('Left blank', rows.find((r) => r.classification === 'unanswered'));
  return out;
}

export function WorkedExamples({ result }: { result: PolicyCheck }) {
  const rows = result.truth_table?.rows;
  if (!rows || rows.length === 0) return null;
  const examples = pickExamples(rows);
  return (
    <section className="ops-block" aria-labelledby="pb-examples-title">
      <h3 id="pb-examples-title">Worked examples</h3>
      <ul className="pb-examples">
        {examples.map(({ label, row }, i) => (
          <li key={i}>
            <span className="pb-ex-label">{label}</span>
            <span>
              Selecting <strong className="mono">{row.selected.length ? row.selected.join(', ') : 'nothing'}</strong> scores{' '}
              <strong className="tabular">{formatScore(row.display_score ?? row.score)}</strong>.
              <span className="text-soft"> {row.explanation}</span>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

const KIND_NOUN: Record<RuleStats['kind'], { one: string; many: string }> = {
  rules: { one: 'Rule', many: 'rules' },
  tiers: { one: 'Tier', many: 'tiers' },
  combinations: { one: 'Combination', many: 'combinations' },
};

/** Per-rule precedence effects: how many of the possible selections each rule actually decides. */
export function PrecedencePanel({ stats }: { stats: RuleStats | null }) {
  if (!stats || stats.items.length === 0) return null;
  const noun = KIND_NOUN[stats.kind];
  const ordered = stats.kind !== 'tiers';
  return (
    <section className="ops-block" aria-labelledby="pb-prec-title">
      <h3 id="pb-prec-title">Which {noun.many} decide the score</h3>
      <p className="ops-hint">
        {ordered ? 'The first matching item wins, so an item can match selections that an earlier one already decides. ' : 'The highest tier reached wins. '}
        Counts are over all {stats.total} possible selections of the sample question.
      </p>
      <div className="table-wrap">
        <table className="table ops-compact">
          <caption className="sr-only">Selections decided by each {noun.one.toLowerCase()}</caption>
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">{noun.one}</th>
              <th scope="col" className="num">Matches</th>
              <th scope="col" className="num">Decides</th>
              <th scope="col">Note</th>
            </tr>
          </thead>
          <tbody>
            {stats.items.map((it) => {
              const dead = it.fires === 0;
              return (
                <tr key={it.index} className={dead ? 'pb-dead' : ''}>
                  <td>{it.index + 1}</td>
                  <td>{it.label}</td>
                  <td className="num">{it.matches}</td>
                  <td className="num"><strong>{it.fires}</strong> of {stats.total}</td>
                  <td className="text-sm">
                    {dead && it.matches === 0 && <span className="pb-warn">Never matches</span>}
                    {dead && it.matches > 0 && (
                      <span className="pb-warn">
                        Unreachable: {it.overridden_by_penalty && it.shadowed_by.length === 0 ? 'the penalty for a wrong option wins' : `earlier ${noun.one.toLowerCase()} ${it.shadowed_by.map((j) => j + 1).join(', ')} decides all ${it.matches}`}
                      </span>
                    )}
                    {!dead && it.fires < it.matches && (
                      <span className="text-soft">Overlaps with {noun.one.toLowerCase()} {it.shadowed_by.map((j) => j + 1).join(', ')}: {it.matches - it.fires} won by the earlier one</span>
                    )}
                  </td>
                </tr>
              );
            })}
            {stats.kind === 'tiers' && stats.penalty_fires != null && stats.penalty_fires > 0 && (
              <tr>
                <td>·</td>
                <td>Penalty for any incorrect option</td>
                <td className="num">{stats.penalty_fires}</td>
                <td className="num"><strong>{stats.penalty_fires}</strong> of {stats.total}</td>
                <td />
              </tr>
            )}
            <tr className={stats.default_fires === 0 ? 'pb-dead' : ''}>
              <td>·</td>
              <td>{stats.kind === 'tiers' ? 'Below the lowest tier' : 'Default'}</td>
              <td className="num">—</td>
              <td className="num"><strong>{stats.default_fires}</strong> of {stats.total}</td>
              <td className="text-sm">
                {stats.default_fires === 0 ? <span className="text-soft">Never used for this sample</span> : null}
                {stats.blank_uses_default ? <span className="pb-warn"> Blank answers fall through to the default</span> : null}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  );
}
