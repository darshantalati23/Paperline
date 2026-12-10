import type { Issue } from '@/lib/types';
import { IssueList, issuesUnder } from '../shared/bits';

type Weights = Record<string, string>;
interface Combination {
  options: string[];
  score: string;
}

/** Option-id keyed weights. Rows follow the sample question's options so the maths can be checked at once. */
export function WeightsEditor({ value, optionIds, onChange, issues }: { value: Weights; optionIds: string[]; onChange: (w: Weights) => void; issues: Issue[] }) {
  const ids = [...optionIds, ...Object.keys(value).filter((k) => !optionIds.includes(k))];
  const set = (id: string, text: string) => {
    const next = { ...value };
    if (text === '') delete next[id];
    else next[id] = text;
    onChange(next);
  };
  return (
    <div className="table-wrap">
      <table className="table ops-compact">
        <caption className="sr-only">Score for each option</caption>
        <thead>
          <tr>
            <th scope="col">Option id</th>
            <th scope="col">Score if selected</th>
            <th scope="col" className="sr-only">Actions</th>
          </tr>
        </thead>
        <tbody>
          {ids.map((id) => (
            <tr key={id}>
              <th scope="row" className="mono">
                {id}
                {!optionIds.includes(id) && <span className="text-mute"> (not in sample)</span>}
              </th>
              <td>
                <input
                  className="input ops-narrow"
                  inputMode="decimal"
                  aria-label={`Score if option ${id} is selected`}
                  placeholder="e.g. 2, -1"
                  value={value[id] ?? ''}
                  onChange={(e) => set(id, e.target.value)}
                />
                {issuesUnder(issues, `params.weights.${id}`).map((i) => (
                  <div key={i.code} className="field-error">{i.message}</div>
                ))}
              </td>
              <td>
                {!optionIds.includes(id) && (
                  <button type="button" className="btn btn-sm btn-quiet" onClick={() => set(id, '')}>
                    Remove
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Table of exact selections and the score each earns. */
export function CombinationsEditor({ value, optionIds, onChange, issues }: { value: Combination[]; optionIds: string[]; onChange: (c: Combination[]) => void; issues: Issue[] }) {
  const update = (i: number, patch: Partial<Combination>) => onChange(value.map((c, j) => (j === i ? { ...c, ...patch } : c)));
  const toggle = (i: number, id: string) => {
    const has = value[i].options.includes(id);
    update(i, { options: has ? value[i].options.filter((o) => o !== id) : [...value[i].options, id] });
  };
  return (
    <div>
      <div className="table-wrap">
        <table className="table ops-compact">
          <caption className="sr-only">Scored combinations</caption>
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">Exactly these options</th>
              <th scope="col">Score</th>
              <th scope="col" className="sr-only">Actions</th>
            </tr>
          </thead>
          <tbody>
            {value.map((c, i) => {
              const all = [...optionIds, ...c.options.filter((o) => !optionIds.includes(o))];
              const rowIssues = issuesUnder(issues, `params.combinations[${i}]`);
              return (
                <tr key={i}>
                  <td>{i + 1}</td>
                  <td>
                    <fieldset className="ops-chips">
                      <legend className="sr-only">Options of combination {i + 1}</legend>
                      {all.map((id) => (
                        <label key={id} className={`ops-chip ${c.options.includes(id) ? 'is-on' : ''}`}>
                          <input type="checkbox" checked={c.options.includes(id)} onChange={() => toggle(i, id)} />
                          <span className="mono">{id}</span>
                        </label>
                      ))}
                    </fieldset>
                    <IssueList issues={rowIssues} />
                  </td>
                  <td>
                    <input
                      className="input ops-narrow"
                      inputMode="decimal"
                      aria-label={`Score of combination ${i + 1}`}
                      value={c.score}
                      onChange={(e) => update(i, { score: e.target.value })}
                    />
                  </td>
                  <td>
                    <button type="button" className="btn btn-sm btn-quiet" onClick={() => onChange(value.filter((_, j) => j !== i))} aria-label={`Remove combination ${i + 1}`}>
                      Remove
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <button type="button" className="btn btn-sm mt-2" onClick={() => onChange([...value, { options: [], score: '0' }])}>
        Add combination
      </button>
    </div>
  );
}
