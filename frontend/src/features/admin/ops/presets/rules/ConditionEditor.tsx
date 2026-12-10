import { COMPARE_OPS, COND_TYPES, VARIABLES, changeCondition, newCondition, type Cond } from './ruleModel';

const MAX_DEPTH = 6; // the backend rejects deeper nesting

interface Props {
  value: Cond;
  onChange: (next: Cond) => void;
  /** Option ids known from the sample question; selection conditions pick from these. */
  optionIds: string[];
  depth?: number;
  /** Accessible prefix, e.g. "Rule 2 condition". */
  name: string;
  onRemove?: () => void;
}

export function ConditionEditor({ value, onChange, optionIds, depth = 0, name, onRemove }: Props) {
  return (
    <div className={`ops-cond ${depth > 0 ? 'is-nested' : ''}`}>
      <div className="ops-cond-head">
        <select
          className="select"
          aria-label={`${name}: type`}
          value={value.type}
          onChange={(e) => onChange(changeCondition(value, e.target.value as Cond['type']))}
        >
          {COND_TYPES.map((t) => (
            <option key={t.id} value={t.id}>
              {t.label}
            </option>
          ))}
        </select>
        {onRemove && (
          <button type="button" className="btn btn-sm btn-quiet" onClick={onRemove} aria-label={`Remove ${name}`}>
            Remove
          </button>
        )}
      </div>
      <ConditionBody value={value} onChange={onChange} optionIds={optionIds} depth={depth} name={name} />
    </div>
  );
}

function ConditionBody({ value, onChange, optionIds, depth, name }: Props & { depth: number }) {
  switch (value.type) {
    case 'unanswered':
      return <p className="ops-hint">Matches when the student selected nothing.</p>;
    case 'exact_match':
      return <p className="ops-hint">Matches when the selected options are exactly the correct ones (or an accepted alternative set).</p>;
    case 'compare': {
      const rhsIsVar = typeof value.value !== 'string';
      return (
        <div className="ops-row">
          <select className="select" aria-label={`${name}: variable`} value={value.var} onChange={(e) => onChange({ ...value, var: e.target.value })}>
            {VARIABLES.map((v) => (
              <option key={v.id} value={v.id}>
                {v.label}
              </option>
            ))}
          </select>
          <select className="select ops-narrow" aria-label={`${name}: operator`} value={value.op} onChange={(e) => onChange({ ...value, op: e.target.value })}>
            {COMPARE_OPS.map((op) => (
              <option key={op} value={op}>
                {op}
              </option>
            ))}
          </select>
          <select
            className="select ops-narrow"
            aria-label={`${name}: compare against`}
            value={rhsIsVar ? 'var' : 'number'}
            onChange={(e) => onChange({ ...value, value: e.target.value === 'var' ? { var: 'total_correct' } : '0' })}
          >
            <option value="number">number</option>
            <option value="var">variable</option>
          </select>
          {typeof value.value === 'string' ? (
            <input
              className="input ops-narrow"
              inputMode="decimal"
              aria-label={`${name}: value`}
              value={value.value}
              onChange={(e) => onChange({ ...value, value: e.target.value })}
            />
          ) : (
            <select
              className="select"
              aria-label={`${name}: variable to compare against`}
              value={value.value.var}
              onChange={(e) => onChange({ ...value, value: { var: e.target.value } })}
            >
              {VARIABLES.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.label}
                </option>
              ))}
            </select>
          )}
        </div>
      );
    }
    case 'selection_equals':
    case 'selection_includes':
    case 'selection_excludes':
      return <OptionPicker name={name} ids={optionIds} value={value.options} onChange={(options) => onChange({ ...value, options })} />;
    case 'and':
    case 'or':
      return (
        <div className="ops-children">
          {value.conditions.map((child, i) => (
            <ConditionEditor
              key={i}
              name={`${name} part ${i + 1}`}
              depth={depth + 1}
              value={child}
              optionIds={optionIds}
              onChange={(next) => onChange({ ...value, conditions: value.conditions.map((c, j) => (j === i ? next : c)) })}
              onRemove={value.conditions.length > 1 ? () => onChange({ ...value, conditions: value.conditions.filter((_, j) => j !== i) }) : undefined}
            />
          ))}
          <button
            type="button"
            className="btn btn-sm"
            disabled={depth + 1 >= MAX_DEPTH || value.conditions.length >= 8}
            onClick={() => onChange({ ...value, conditions: [...value.conditions, newCondition('exact_match')] })}
          >
            Add condition to this group
          </button>
        </div>
      );
    case 'not':
      return (
        <div className="ops-children">
          <ConditionEditor
            name={`${name} negated`}
            depth={depth + 1}
            value={value.condition}
            optionIds={optionIds}
            onChange={(condition) => onChange({ ...value, condition })}
          />
        </div>
      );
  }
}

/** Checkbox set over the sample's option ids; ids already in the rule but unknown to the sample stay visible. */
function OptionPicker({ name, ids, value, onChange }: { name: string; ids: string[]; value: string[]; onChange: (v: string[]) => void }) {
  const all = [...ids, ...value.filter((v) => !ids.includes(v))];
  const toggle = (id: string) => onChange(value.includes(id) ? value.filter((v) => v !== id) : [...value, id]);
  return (
    <fieldset className="ops-chips">
      <legend className="sr-only">{name}: options</legend>
      {all.map((id) => (
        <label key={id} className={`ops-chip ${value.includes(id) ? 'is-on' : ''}`}>
          <input type="checkbox" checked={value.includes(id)} onChange={() => toggle(id)} />
          <span className="mono">{id}</span>
          {!ids.includes(id) && <span className="text-mute"> (not in sample)</span>}
        </label>
      ))}
      {all.length === 0 && <span className="ops-hint">Add options to the sample question first.</span>}
    </fieldset>
  );
}

export { newCondition };
