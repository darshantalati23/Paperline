/** Editors for numeric acceptance rules (exact / range / tolerance). Numbers stay strings, as the API expects. */
import { Checkbox } from '@/components/ui';
import type { NumericRule } from '@/lib/types';
import { newRule } from '../defaults';
import { Icon, ICONS, RowButtons } from './common';

export function describeRule(r: NumericRule): string {
  if (r.type === 'exact') return `= ${r.value || '…'}`;
  if (r.type === 'range') return `${r.min_inclusive === false ? '(' : '['}${r.min || '…'}, ${r.max || '…'}${r.max_inclusive === false ? ')' : ']'}`;
  return `${r.value || '…'} ± ${r.absolute ? r.absolute : r.relative ? `${r.relative} (relative)` : '…'}`;
}

function RuleRow({ rule, onChange, onRemove, canRemove, label }: {
  rule: NumericRule; onChange: (r: NumericRule) => void; onRemove: () => void; canRemove: boolean; label: string;
}) {
  const set = (patch: Partial<NumericRule>) => onChange({ ...rule, ...patch });
  const switchType = (type: NumericRule['type']) => {
    if (type === 'exact') onChange({ type, value: rule.value ?? '' });
    else if (type === 'range') onChange({ type, min: rule.min ?? rule.value ?? '', max: rule.max ?? rule.value ?? '', min_inclusive: true, max_inclusive: true });
    else onChange({ type, value: rule.value ?? '', absolute: rule.absolute ?? '' });
  };
  const toleranceKind = rule.relative !== undefined ? 'relative' : 'absolute';
  return (
    <div className="flex flex-wrap items-end gap-2 rounded border border-line bg-white p-2">
      <label className="field" style={{ width: 130 }}>
        <span className="field-label">Rule</span>
        <select className="select" value={rule.type} aria-label={`${label} rule type`} onChange={(e) => switchType(e.target.value as NumericRule['type'])}>
          <option value="exact">Exact value</option>
          <option value="range">Range</option>
          <option value="tolerance">Tolerance</option>
        </select>
      </label>
      {rule.type === 'exact' && (
        <label className="field" style={{ width: 120 }}>
          <span className="field-label">Value</span>
          <input className="input" inputMode="decimal" value={rule.value ?? ''} aria-label={`${label} value`} onChange={(e) => set({ value: e.target.value })} />
        </label>
      )}
      {rule.type === 'range' && (
        <>
          <label className="field" style={{ width: 90 }}>
            <span className="field-label">Min</span>
            <input className="input" inputMode="decimal" value={rule.min ?? ''} aria-label={`${label} minimum`} onChange={(e) => set({ min: e.target.value })} />
          </label>
          <label className="field" style={{ width: 90 }}>
            <span className="field-label">Max</span>
            <input className="input" inputMode="decimal" value={rule.max ?? ''} aria-label={`${label} maximum`} onChange={(e) => set({ max: e.target.value })} />
          </label>
          <div className="grid gap-0.5 pb-1">
            <Checkbox label="Min included" checked={rule.min_inclusive !== false} onChange={(v) => set({ min_inclusive: v })} />
            <Checkbox label="Max included" checked={rule.max_inclusive !== false} onChange={(v) => set({ max_inclusive: v })} />
          </div>
        </>
      )}
      {rule.type === 'tolerance' && (
        <>
          <label className="field" style={{ width: 100 }}>
            <span className="field-label">Value</span>
            <input className="input" inputMode="decimal" value={rule.value ?? ''} aria-label={`${label} centre value`} onChange={(e) => set({ value: e.target.value })} />
          </label>
          <label className="field" style={{ width: 120 }}>
            <span className="field-label">Tolerance</span>
            <select
              className="select"
              value={toleranceKind}
              aria-label={`${label} tolerance kind`}
              onChange={(e) => {
                const amount = rule.absolute ?? rule.relative ?? '';
                const { absolute: _a, relative: _r, ...rest } = rule;
                void _a; void _r;
                onChange(e.target.value === 'relative' ? { ...rest, relative: amount } : { ...rest, absolute: amount });
              }}
            >
              <option value="absolute">Absolute (±)</option>
              <option value="relative">Relative (fraction)</option>
            </select>
          </label>
          <label className="field" style={{ width: 90 }}>
            <span className="field-label">{toleranceKind === 'relative' ? 'e.g. 0.01 = 1%' : 'Amount'}</span>
            <input
              className="input"
              inputMode="decimal"
              value={(toleranceKind === 'relative' ? rule.relative : rule.absolute) ?? ''}
              aria-label={`${label} tolerance amount`}
              onChange={(e) => set(toleranceKind === 'relative' ? { relative: e.target.value } : { absolute: e.target.value })}
            />
          </label>
        </>
      )}
      <span className="ml-auto pb-0.5"><RowButtons noun={label} index={0} count={1} onRemove={onRemove} canRemove={canRemove} /></span>
    </div>
  );
}

export function RuleList({ rules, onChange, label, min = 1 }: {
  rules: NumericRule[]; onChange: (r: NumericRule[]) => void; label: string; min?: number;
}) {
  return (
    <div className="grid gap-2">
      {rules.map((r, i) => (
        <RuleRow
          key={i}
          label={`${label} ${i + 1}`}
          rule={r}
          canRemove={rules.length > min}
          onChange={(nr) => onChange(rules.map((x, j) => (j === i ? nr : x)))}
          onRemove={() => onChange(rules.filter((_, j) => j !== i))}
        />
      ))}
      <div>
        <button type="button" className="btn btn-sm" onClick={() => onChange([...rules, newRule() as NumericRule])}>
          <Icon d={ICONS.plus} /> Add rule
        </button>
      </div>
    </div>
  );
}

export interface PartialRule { match: NumericRule; fraction: string }

export function PartialRules({ partial, onChange }: { partial: PartialRule[]; onChange: (p: PartialRule[]) => void }) {
  return (
    <div className="grid gap-2">
      {partial.map((p, i) => (
        <div key={i} className="grid gap-1">
          <RuleRow
            label={`Partial rule ${i + 1}`}
            rule={p.match}
            canRemove
            onChange={(m) => onChange(partial.map((x, j) => (j === i ? { ...x, match: m } : x)))}
            onRemove={() => onChange(partial.filter((_, j) => j !== i))}
          />
          <label className="field" style={{ width: 200 }}>
            <span className="field-label">Fraction of full marks</span>
            <input
              className="input"
              value={p.fraction}
              placeholder="1/2"
              aria-label={`Partial rule ${i + 1} fraction`}
              onChange={(e) => onChange(partial.map((x, j) => (j === i ? { ...x, fraction: e.target.value } : x)))}
            />
          </label>
        </div>
      ))}
      <div>
        <button type="button" className="btn btn-sm" onClick={() => onChange([...partial, { match: newRule() as NumericRule, fraction: '1/2' }])}>
          <Icon d={ICONS.plus} /> Add partial-credit rule
        </button>
      </div>
    </div>
  );
}
