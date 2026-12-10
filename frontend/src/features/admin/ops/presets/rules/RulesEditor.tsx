import { DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent } from '@dnd-kit/core';
import { SortableContext, arrayMove, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import type { Issue } from '@/lib/types';
import { IssueList, issuesUnder } from '../../shared/bits';
import type { Params } from '../../types';
import { ActionEditor } from './ActionEditor';
import { ConditionEditor } from './ConditionEditor';
import type { RuleStats } from '../policyTypes';
import { describeAction, describeCondition, newRule, type Action, type Rule } from './ruleModel';

const MAX_RULES = 50;

interface Props {
  params: Params;
  onChange: (next: Params) => void;
  optionIds: string[];
  issues: Issue[];
  stats?: RuleStats | null;
}

/**
 * Ordered condition -> outcome rules. Order matters (the first matching rule wins), so the list
 * can be reordered by dragging the handle or with the Move up / Move down buttons, which keep the
 * editor usable from the keyboard and on touch screens.
 */
export function RulesEditor({ params, onChange, optionIds, issues, stats = null }: Props) {
  const ruleStats = stats?.kind === 'rules' ? stats : null;
  const rules = (params.rules as Rule[] | undefined) ?? [];
  const defaultAction = (params.default as Action | undefined) ?? { type: 'score', value: '0' };
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const ids = rules.map((_, i) => `rule-${i}`);

  const setRules = (next: Rule[]) => onChange({ ...params, rules: next });
  const move = (from: number, to: number) => {
    if (to < 0 || to >= rules.length) return;
    setRules(arrayMove(rules, from, to));
  };
  const onDragEnd = (e: DragEndEvent) => {
    if (!e.over || e.active.id === e.over.id) return;
    move(ids.indexOf(String(e.active.id)), ids.indexOf(String(e.over.id)));
  };
  const field = (key: 'min_score' | 'max_score') => (
    <div className="field">
      <label className="field-label" htmlFor={`rules-${key}`}>
        {key === 'min_score' ? 'Lowest possible score' : 'Highest possible score'}
      </label>
      <input
        id={`rules-${key}`}
        className="input"
        inputMode="decimal"
        value={String(params[key] ?? '')}
        onChange={(e) => onChange({ ...params, [key]: e.target.value })}
      />
      {issuesUnder(issues, `params.${key}`).map((i) => (
        <span key={i.code} className="field-error">{i.message}</span>
      ))}
    </div>
  );

  return (
    <div className="ops-rules">
      <p className="ops-hint">
        Rules are checked from top to bottom. <strong>The first rule whose condition matches decides the score</strong>; if none matches,
        the default outcome applies. The result is then limited to the lowest and highest score below.
      </p>
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        <SortableContext items={ids} strategy={verticalListSortingStrategy}>
          <ol className="ops-rule-list">
            {rules.map((rule, i) => (
              <RuleCard
                key={ids[i]}
                id={ids[i]}
                index={i}
                count={rules.length}
                rule={rule}
                optionIds={optionIds}
                issues={issuesUnder(issues, `params.rules[${i}]`)}
                fires={ruleStats?.items[i] ? { ...ruleStats.items[i], total: ruleStats.total } : null}
                onChange={(next) => setRules(rules.map((r, j) => (j === i ? next : r)))}
                onMove={(delta) => move(i, i + delta)}
                onRemove={() => setRules(rules.filter((_, j) => j !== i))}
              />
            ))}
          </ol>
        </SortableContext>
      </DndContext>
      <div className="mt-2">
        <button type="button" className="btn btn-sm" disabled={rules.length >= MAX_RULES} onClick={() => setRules([...rules, newRule()])}>
          Add rule
        </button>
        {rules.length === 0 && <span className="ops-hint ml-2">No rules yet: every selection gets the default outcome.</span>}
      </div>

      <section className="ops-default" aria-labelledby="rules-default-title">
        <h4 id="rules-default-title">Default outcome (required)</h4>
        <p className="ops-hint">Applies when no rule above matches.</p>
        <ActionEditor name="Default outcome" value={defaultAction} onChange={(a) => onChange({ ...params, default: a })} />
        {ruleStats && (
          <p className={`ops-hint mt-1 ${ruleStats.default_fires === 0 ? 'pb-warn-text' : ''}`}>
            {ruleStats.default_fires === 0
              ? `The default is never used for the sample question: every one of the ${ruleStats.total} selections is decided by a rule.`
              : `The default decides ${ruleStats.default_fires} of ${ruleStats.total} selections of the sample question.`}
            {ruleStats.blank_uses_default && ' A blank answer falls through to the default; add a "nothing selected" rule to treat blanks separately.'}
          </p>
        )}
        <IssueList issues={issuesUnder(issues, 'params.default')} />
        <div className="ops-grid-2 mt-3">
          {field('min_score')}
          {field('max_score')}
        </div>
      </section>
    </div>
  );
}

function RuleCard(props: {
  id: string;
  index: number;
  count: number;
  rule: Rule;
  optionIds: string[];
  issues: Issue[];
  onChange: (r: Rule) => void;
  onMove: (delta: number) => void;
  onRemove: () => void;
  fires: { matches: number; fires: number; shadowed_by: number[]; total: number } | null;
}) {
  const { id, index, count, rule, optionIds, issues, fires, onChange, onMove, onRemove } = props;
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({ id });
  const n = index + 1;
  const hasError = issues.some((i) => i.level === 'error');
  return (
    <li
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={`ops-rule ${isDragging ? 'is-dragging' : ''} ${hasError ? 'has-error' : ''}`}
    >
      <div className="ops-rule-head">
        <button
          type="button"
          ref={setActivatorNodeRef}
          className="btn btn-quiet btn-icon ops-handle"
          aria-label={`Drag rule ${n} to reorder`}
          {...attributes}
          {...listeners}
        >
          <svg width="12" height="16" viewBox="0 0 12 16" aria-hidden="true">
            <path d="M3 3h2M7 3h2M3 8h2M7 8h2M3 13h2M7 13h2" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
          </svg>
        </button>
        <span className="ops-rule-no">Rule {n}</span>
        <input
          className="input ops-rule-label"
          aria-label={`Rule ${n} label`}
          placeholder="Label (optional), e.g. Any wrong option"
          value={rule.label ?? ''}
          maxLength={80}
          onChange={(e) => onChange({ ...rule, label: e.target.value })}
        />
        <div className="ops-rule-actions">
          <button type="button" className="btn btn-sm" disabled={index === 0} onClick={() => onMove(-1)} aria-label={`Move rule ${n} up`}>
            Move up
          </button>
          <button type="button" className="btn btn-sm" disabled={index === count - 1} onClick={() => onMove(1)} aria-label={`Move rule ${n} down`}>
            Move down
          </button>
          <button type="button" className="btn btn-sm btn-danger" onClick={onRemove} aria-label={`Remove rule ${n}`}>
            Remove
          </button>
        </div>
      </div>
      <p className="ops-rule-sentence">
        If <em>{describeCondition(rule.when) || '…'}</em>, then <em>{describeAction(rule.then) || '…'}</em>.
      </p>
      <div className="ops-rule-body">
        <div>
          <div className="ops-subtitle">When</div>
          <ConditionEditor name={`Rule ${n} condition`} value={rule.when} optionIds={optionIds} onChange={(when) => onChange({ ...rule, when })} />
        </div>
        <div>
          <div className="ops-subtitle">Then</div>
          <ActionEditor name={`Rule ${n} outcome`} value={rule.then} onChange={(then) => onChange({ ...rule, then })} />
        </div>
      </div>
      {fires && (
        <p className={`pb-fires ${fires.fires === 0 ? 'is-dead' : ''}`} data-testid={`rule-fires-${n}`}>
          Decides <strong>{fires.fires} of {fires.total}</strong> selections of the sample question
          {fires.matches > fires.fires && fires.fires > 0 && ` (it also matches ${fires.matches - fires.fires} that earlier rule${fires.shadowed_by.length === 1 ? '' : 's'} ${fires.shadowed_by.map((j) => j + 1).join(', ')} already decide)`}
          {fires.fires === 0 && fires.matches > 0 && `: ${fires.matches === 1 ? 'the only selection it matches is' : `all ${fires.matches} selections it matches are`} already decided by earlier rule${fires.shadowed_by.length === 1 ? '' : 's'} ${fires.shadowed_by.map((j) => j + 1).join(', ')}, so it can never fire`}
          {fires.fires === 0 && fires.matches === 0 && ': it matches no selection at all'}
          .
        </p>
      )}
      <IssueList issues={issues} />
    </li>
  );
}
