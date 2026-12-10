/** Visual editors for the `msq_threshold` (score tiers) and `msq_groups` (option groups) parameters. */
import type { Issue } from '@/lib/types';
import { IssueList, issuesUnder } from '../shared/bits';
import type { RuleStats } from './policyTypes';

export interface Tier {
  min_correct: number;
  score: string;
}

export function TiersEditor({ value, issues, stats, onChange }: { value: Tier[]; issues: Issue[]; stats: RuleStats | null; onChange: (t: Tier[]) => void }) {
  const update = (i: number, patch: Partial<Tier>) => onChange(value.map((t, j) => (j === i ? { ...t, ...patch } : t)));
  const tierStats = stats?.kind === 'tiers' ? stats : null;
  return (
    <div>
      <p className="ops-hint">The highest tier reached applies, whatever the order of this list. Fewer correct options than the lowest tier score the "other selection" value.</p>
      <div className="table-wrap">
        <table className="table ops-compact">
          <caption className="sr-only">Score tiers</caption>
          <thead>
            <tr>
              <th scope="col">Tier</th>
              <th scope="col">At least this many correct options</th>
              <th scope="col">Score</th>
              <th scope="col">Applies to</th>
              <th scope="col"><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {value.map((t, i) => {
              const row = issuesUnder(issues, `params.tiers[${i}]`);
              const s = tierStats?.items[i];
              return (
                <tr key={i}>
                  <td>{i + 1}</td>
                  <td>
                    <input
                      className="input ops-narrow"
                      type="number"
                      min={1}
                      max={10}
                      aria-label={`Tier ${i + 1}: minimum correct options`}
                      value={Number.isFinite(t.min_correct) ? t.min_correct : ''}
                      onChange={(e) => update(i, { min_correct: e.target.value === '' ? NaN : Number(e.target.value) })}
                    />
                  </td>
                  <td>
                    <input className="input ops-narrow" inputMode="decimal" aria-label={`Tier ${i + 1}: score`} value={t.score} onChange={(e) => update(i, { score: e.target.value })} />
                  </td>
                  <td className="text-sm text-soft">
                    {s && tierStats ? (
                      <span>
                        {s.fires} of {tierStats.total} selections
                        {s.fires === 0 && <span className="pb-warn"> · never decides a score</span>}
                      </span>
                    ) : (
                      <span className="text-mute">—</span>
                    )}
                    <IssueList issues={row} />
                  </td>
                  <td>
                    <button type="button" className="btn btn-sm btn-quiet" disabled={value.length <= 1} onClick={() => onChange(value.filter((_, j) => j !== i))} aria-label={`Remove tier ${i + 1}`}>
                      Remove
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <button type="button" className="btn btn-sm mt-2" disabled={value.length >= 10} onClick={() => onChange([...value, { min_correct: Math.max(1, ...value.map((t) => (Number.isFinite(t.min_correct) ? t.min_correct : 0))) + 1, score: '0' }])}>
        Add tier
      </button>
      {tierStats && tierStats.penalty_fires != null && tierStats.penalty_fires > 0 && (
        <p className="ops-hint mt-1">The any-incorrect-option penalty decides {tierStats.penalty_fires} of {tierStats.total} selections.</p>
      )}
    </div>
  );
}

export interface Group {
  name: string;
  options: string[];
  mode: 'all_or_nothing' | 'per_correct';
  score?: string;
  otherwise?: string;
  per_correct?: string;
  per_incorrect?: string;
}

export function newGroup(n: number, used: string[], optionIds: string[]): Group {
  const free = optionIds.filter((o) => !used.includes(o));
  return { name: `Group ${n}`, options: free.slice(0, 1), mode: 'all_or_nothing', score: '1', otherwise: '0' };
}

export function GroupsEditor({ value, optionIds, issues, onChange }: { value: Group[]; optionIds: string[]; issues: Issue[]; onChange: (g: Group[]) => void }) {
  const update = (i: number, patch: Partial<Group>) => onChange(value.map((g, j) => (j === i ? { ...g, ...patch } : g)));
  const owner = (id: string) => value.findIndex((g) => g.options.includes(id));
  const toggle = (i: number, id: string) => {
    const g = value[i];
    update(i, { options: g.options.includes(id) ? g.options.filter((o) => o !== id) : [...g.options, id] });
  };
  const ungrouped = optionIds.filter((o) => owner(o) === -1);
  return (
    <div>
      <p className="ops-hint">
        Each option belongs to at most one group. A group is scored on its own and the group scores are added (then limited by the lowest and
        highest score below).
      </p>
      <ol className="pb-groups">
        {value.map((g, i) => {
          const row = issuesUnder(issues, `params.groups[${i}]`);
          const n = i + 1;
          return (
            <li key={i} className={`pb-group ${row.some((x) => x.level === 'error') ? 'has-error' : ''}`}>
              <div className="pb-group-head">
                <span className="ops-rule-no">Group {n}</span>
                <input className="input pb-grow" aria-label={`Group ${n} name`} value={g.name} maxLength={80} onChange={(e) => update(i, { name: e.target.value })} />
                <button type="button" className="btn btn-sm btn-danger" disabled={value.length <= 1} onClick={() => onChange(value.filter((_, j) => j !== i))} aria-label={`Remove group ${n}`}>
                  Remove
                </button>
              </div>
              <fieldset className="ops-chips mt-2">
                <legend className="ops-subtitle">Options in this group</legend>
                {[...optionIds, ...g.options.filter((o) => !optionIds.includes(o))].map((id) => {
                  const taken = owner(id) !== -1 && owner(id) !== i;
                  return (
                    <label key={id} className={`ops-chip ${g.options.includes(id) ? 'is-on' : ''}`} title={taken ? `Already in group ${owner(id) + 1}` : undefined}>
                      <input type="checkbox" checked={g.options.includes(id)} disabled={taken} onChange={() => toggle(i, id)} />
                      <span className="mono">{id}</span>
                    </label>
                  );
                })}
              </fieldset>
              <div className="pb-group-fields mt-2">
                <div className="field">
                  <label className="field-label" htmlFor={`g${i}-mode`}>Scored</label>
                  <select
                    id={`g${i}-mode`}
                    className="select"
                    value={g.mode}
                    onChange={(e) =>
                      update(i, e.target.value === 'per_correct'
                        ? { mode: 'per_correct', per_correct: g.per_correct ?? '1', per_incorrect: g.per_incorrect ?? '0' }
                        : { mode: 'all_or_nothing', score: g.score ?? '1', otherwise: g.otherwise ?? '0' })
                    }
                  >
                    <option value="all_or_nothing">All or nothing (exactly the group's correct options)</option>
                    <option value="per_correct">Per option (add for correct, subtract for wrong)</option>
                  </select>
                </div>
                {g.mode === 'all_or_nothing' ? (
                  <>
                    <NumField id={`g${i}-score`} label="Score when exactly right" value={g.score ?? ''} onChange={(v) => update(i, { score: v })} />
                    <NumField id={`g${i}-otherwise`} label="Score otherwise" value={g.otherwise ?? ''} onChange={(v) => update(i, { otherwise: v })} />
                  </>
                ) : (
                  <>
                    <NumField id={`g${i}-pc`} label="Per correct option selected" value={g.per_correct ?? ''} onChange={(v) => update(i, { per_correct: v })} />
                    <NumField id={`g${i}-pi`} label="Deducted per wrong option selected" value={g.per_incorrect ?? ''} onChange={(v) => update(i, { per_incorrect: v })} />
                  </>
                )}
              </div>
              <IssueList issues={row} />
            </li>
          );
        })}
      </ol>
      {ungrouped.length > 0 && (
        <p className="ops-hint mt-1">Not in any group (never affects the score): <span className="mono">{ungrouped.join(', ')}</span></p>
      )}
      <button type="button" className="btn btn-sm mt-2" disabled={value.length >= 10} onClick={() => onChange([...value, newGroup(value.length + 1, value.flatMap((g) => g.options), optionIds)])}>
        Add group
      </button>
    </div>
  );
}

function NumField({ id, label, value, onChange }: { id: string; label: string; value: string; onChange: (v: string) => void }) {
  return (
    <div className="field">
      <label className="field-label" htmlFor={id}>{label}</label>
      <input id={id} className="input ops-narrow-lg" inputMode="decimal" value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}
