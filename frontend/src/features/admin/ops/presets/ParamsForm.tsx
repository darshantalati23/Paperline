import { useId } from 'react';
import type { Issue } from '@/lib/types';
import { IssueList, issuesUnder } from '../shared/bits';
import type { JsonSchema, Params } from '../types';
import { ENUM_LABELS, FIELD_INFO, isStringish, orderedFields } from './fieldInfo';
import { CombinationsEditor, WeightsEditor } from './OptionTables';
import type { RuleStats } from './policyTypes';
import { GroupsEditor, TiersEditor, type Group, type Tier } from './StrategyEditors';
import { ActionEditor } from './rules/ActionEditor';
import { RulesEditor } from './rules/RulesEditor';
import type { Action } from './rules/ruleModel';

interface Props {
  schema: JsonSchema;
  params: Params;
  onChange: (next: Params) => void;
  optionIds: string[];
  issues: Issue[];
  /** Precedence statistics of the last validation (rules, tiers, combinations). */
  stats?: RuleStats | null;
}

/**
 * Generates the editing form from a strategy's JSON Schema, so a new strategy added in the
 * backend is editable immediately. Structured parameters (weights, combinations, rules) have
 * dedicated editors; everything else is a text input, select or checkbox.
 */
export function ParamsForm({ schema, params, onChange, optionIds, issues, stats = null }: Props) {
  const fields = orderedFields(schema);
  const required = new Set(schema.required ?? []);
  const hasRules = fields.includes('rules');
  // msq_rules owns default/min/max inside the rule editor, next to the rules they limit.
  const handled = hasRules ? new Set(['rules', 'default', 'min_score', 'max_score']) : new Set<string>();

  return (
    <div className="ops-form">
      {fields
        .filter((f) => !handled.has(f))
        .map((name) => (
          <ParamField
            key={name}
            name={name}
            schema={schema.properties![name]}
            required={required.has(name)}
            value={params[name]}
            optionIds={optionIds}
            issues={issues}
            stats={stats}
            onChange={(v) => {
              const next = { ...params };
              if (v === undefined) delete next[name];
              else next[name] = v;
              onChange(next);
            }}
          />
        ))}
      {hasRules && <RulesEditor params={params} onChange={onChange} optionIds={optionIds} issues={issues} stats={stats} />}
      <IssueList issues={issues.filter((i) => i.path === 'params' || i.path === '')} />
    </div>
  );
}

function ParamField(props: {
  name: string;
  schema: JsonSchema;
  required: boolean;
  value: unknown;
  optionIds: string[];
  issues: Issue[];
  stats: RuleStats | null;
  onChange: (v: unknown) => void;
}) {
  const { name, schema, required, value, optionIds, issues, stats, onChange } = props;
  const id = useId();
  const info = FIELD_INFO[name] ?? { label: schema.title ?? name };
  const own = issuesUnder(issues, `params.${name}`);
  const structured = name === 'weights' || name === 'combinations' || name === 'tiers' || name === 'groups' || (name === 'default' && !isStringish(schema));

  const control = (() => {
    if (name === 'weights') {
      return <WeightsEditor value={(value as Record<string, string>) ?? {}} optionIds={optionIds} issues={own} onChange={(w) => onChange(w)} />;
    }
    if (name === 'combinations') {
      return <CombinationsEditor value={(value as { options: string[]; score: string }[]) ?? []} optionIds={optionIds} issues={own} onChange={(c) => onChange(c)} />;
    }
    if (name === 'tiers') {
      return <TiersEditor value={(value as Tier[]) ?? []} issues={own} stats={stats} onChange={(t) => onChange(t)} />;
    }
    if (name === 'groups') {
      return <GroupsEditor value={(value as Group[]) ?? []} optionIds={optionIds} issues={own} onChange={(g) => onChange(g)} />;
    }
    if (structured) {
      return <ActionEditor name={info.label} value={(value as Action) ?? { type: 'score', value: '0' }} onChange={(a) => onChange(a)} />;
    }
    if (schema.enum) {
      return (
        <select id={id} className="select" value={String(value ?? schema.enum[0])} onChange={(e) => onChange(e.target.value)}>
          {schema.enum.map((v) => (
            <option key={v} value={v}>
              {ENUM_LABELS[v] ?? v}
            </option>
          ))}
        </select>
      );
    }
    if (schema.type === 'boolean') {
      return <input id={id} type="checkbox" checked={Boolean(value)} onChange={(e) => onChange(e.target.checked)} />;
    }
    return (
      <input
        id={id}
        className="input ops-narrow-lg"
        inputMode="decimal"
        autoComplete="off"
        placeholder={required ? 'e.g. 4, -1, 1/3' : 'optional'}
        aria-invalid={own.some((i) => i.level === 'error') || undefined}
        value={value == null ? '' : String(value)}
        // Empty optional values are omitted so the backend default applies.
        onChange={(e) => onChange(e.target.value === '' && !required ? undefined : e.target.value)}
      />
    );
  })();

  return (
    <div className="ops-param">
      {structured ? (
        <div className="field-label" id={`${id}-label`}>{info.label}{required && <span aria-hidden="true"> *</span>}</div>
      ) : (
        <label className="field-label" htmlFor={id}>
          {info.label}
          {required && <span aria-hidden="true"> *</span>}
        </label>
      )}
      {info.hint && <div className="field-hint">{info.hint}</div>}
      {control}
      {/* Weights and combinations show per-row findings inside their tables; only group-level ones belong here. */}
      <IssueList issues={['weights', 'combinations', 'tiers', 'groups'].includes(name) ? own.filter((i) => i.path === `params.${name}`) : own} />
    </div>
  );
}
