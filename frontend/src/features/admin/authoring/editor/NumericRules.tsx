/**
 * Editors for numeric acceptance rules: exact / range / tolerance and, since V2, significant figures and
 * decimal places. Numbers stay strings, as the API expects.
 *
 * Precedence on the server: the accepted rules are tried first (any match = full marks), then the partial-credit
 * rules in the order listed; the first partial rule that matches decides the fraction.
 */
import { Checkbox } from '@/components/ui';
import type { NumericRule } from '@/lib/types';
import { newRule } from '../defaults';
import { Icon, ICONS, RowButtons } from './common';
import { countSignificantFigures, roundToPlaces, roundToSignificant } from './numericPreview';

/** `NumericRule` from the shared types plus the V2 precision rules. */
export interface AnyNumericRule extends Omit<NumericRule, 'type'> {
  type: NumericRule['type'] | 'significant_figures' | 'decimal_places';
  figures?: number;
  mode?: 'round' | 'at_least';
  places?: number;
  rounding?: 'half_up' | 'truncate';
  require_exact_places?: boolean;
}

/** What a precision rule accepts, as a sentence; null when the value is not a plain decimal yet. */
export function previewPrecision(r: AnyNumericRule): string | null {
  if (r.type === 'significant_figures') {
    const target = roundToSignificant(r.value ?? '', r.figures ?? 0);
    if (target === null) return null;
    const typed = countSignificantFigures(target);
    if (r.mode !== 'at_least' && typed !== r.figures) {
      return `Rounds to ${target}, which cannot be typed with exactly ${r.figures} significant figure${r.figures === 1 ? '' : 's'} (${typed} when written). Use "at least" or a different value.`;
    }
    return r.mode === 'at_least'
      ? `Accepts ${target}, also written with extra trailing zeros (for example ${target.includes('.') ? `${target}0` : `${target}.0`}).`
      : `Students must type exactly ${target}.`;
  }
  if (r.type === 'decimal_places') {
    const target = roundToPlaces(r.value ?? '', r.places ?? -1, r.rounding ?? 'half_up');
    if (target === null) return null;
    return r.require_exact_places ? `Students must type exactly ${target}.` : `Accepts ${target} (extra trailing zeros are fine).`;
  }
  return null;
}

export function describeRule(r: AnyNumericRule): string {
  if (r.type === 'exact') return `= ${r.value || '…'}`;
  if (r.type === 'significant_figures') return `${r.value || '…'} to ${r.figures ?? '…'} s.f.`;
  if (r.type === 'decimal_places') return `${r.value || '…'} to ${r.places ?? '…'} d.p.`;
  if (r.type === 'range') return `${r.min_inclusive === false ? '(' : '['}${r.min || '…'}, ${r.max || '…'}${r.max_inclusive === false ? ')' : ']'}`;
  return `${r.value || '…'} ± ${r.absolute ? r.absolute : r.relative ? `${r.relative} (relative)` : '…'}`;
}

function RuleRow({ rule, onChange, onRemove, canRemove, label }: {
  rule: AnyNumericRule; onChange: (r: AnyNumericRule) => void; onRemove: () => void; canRemove: boolean; label: string;
}) {
  const set = (patch: Partial<AnyNumericRule>) => onChange({ ...rule, ...patch });
  const switchType = (type: AnyNumericRule['type']) => {
    if (type === 'significant_figures') onChange({ type, value: rule.value ?? '', figures: 3, mode: 'round' });
    else if (type === 'decimal_places') onChange({ type, value: rule.value ?? '', places: 2, rounding: 'half_up', require_exact_places: false });
    else if (type === 'exact') onChange({ type, value: rule.value ?? '' });
    else if (type === 'range') onChange({ type, min: rule.min ?? rule.value ?? '', max: rule.max ?? rule.value ?? '', min_inclusive: true, max_inclusive: true });
    else onChange({ type, value: rule.value ?? '', absolute: rule.absolute ?? '' });
  };
  const toleranceKind = rule.relative !== undefined ? 'relative' : 'absolute';
  return (
    <div className="flex flex-wrap items-end gap-2 rounded border border-line bg-white p-2">
      <label className="field" style={{ width: 160 }}>
        <span className="field-label">Rule</span>
        <select className="select" value={rule.type} aria-label={`${label} rule type`} onChange={(e) => switchType(e.target.value as AnyNumericRule['type'])}>
          <option value="exact">Exact value</option>
          <option value="range">Range</option>
          <option value="tolerance">Tolerance</option>
          <option value="significant_figures">Significant figures</option>
          <option value="decimal_places">Decimal places</option>
        </select>
      </label>
      {rule.type === 'exact' && (
        <label className="field" style={{ width: 120 }}>
          <span className="field-label">Value</span>
          <input className="input" inputMode="decimal" value={rule.value ?? ''} aria-label={`${label} value`} onChange={(e) => set({ value: e.target.value })} />
        </label>
      )}
      {rule.type === 'significant_figures' && (
        <>
          <label className="field" style={{ width: 120 }}>
            <span className="field-label">Value</span>
            <input className="input" inputMode="decimal" value={rule.value ?? ''} aria-label={`${label} value`} onChange={(e) => set({ value: e.target.value })} />
          </label>
          <label className="field" style={{ width: 90 }}>
            <span className="field-label">Figures</span>
            <input
              className="input"
              type="number"
              min={1}
              max={15}
              value={rule.figures ?? ''}
              aria-label={`${label} significant figures`}
              onChange={(e) => set({ figures: e.target.value === '' ? undefined : Number(e.target.value) })}
            />
          </label>
          <label className="field" style={{ width: 190 }}>
            <span className="field-label">Must be written with</span>
            <select className="select" value={rule.mode ?? 'round'} aria-label={`${label} figures mode`} onChange={(e) => set({ mode: e.target.value as 'round' | 'at_least' })}>
              <option value="round">Exactly that many</option>
              <option value="at_least">At least that many</option>
            </select>
          </label>
        </>
      )}
      {rule.type === 'decimal_places' && (
        <>
          <label className="field" style={{ width: 120 }}>
            <span className="field-label">Value</span>
            <input className="input" inputMode="decimal" value={rule.value ?? ''} aria-label={`${label} value`} onChange={(e) => set({ value: e.target.value })} />
          </label>
          <label className="field" style={{ width: 90 }}>
            <span className="field-label">Places</span>
            <input
              className="input"
              type="number"
              min={0}
              max={12}
              value={rule.places ?? ''}
              aria-label={`${label} decimal places`}
              onChange={(e) => set({ places: e.target.value === '' ? undefined : Number(e.target.value) })}
            />
          </label>
          <label className="field" style={{ width: 170 }}>
            <span className="field-label">Rounding</span>
            <select className="select" value={rule.rounding ?? 'half_up'} aria-label={`${label} rounding`} onChange={(e) => set({ rounding: e.target.value as 'half_up' | 'truncate' })}>
              <option value="half_up">Round half up</option>
              <option value="truncate">Cut off (truncate)</option>
            </select>
          </label>
          <div className="pb-1">
            <Checkbox label="Require exactly that many decimals as typed" checked={Boolean(rule.require_exact_places)} onChange={(v) => set({ require_exact_places: v })} />
          </div>
        </>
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
      {previewPrecision(rule) && <p className="w-full text-xs text-soft" data-testid="precision-preview">{previewPrecision(rule)}</p>}
    </div>
  );
}

export function RuleList({ rules, onChange, label, min = 1 }: {
  rules: AnyNumericRule[]; onChange: (r: AnyNumericRule[]) => void; label: string; min?: number;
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
        <button type="button" className="btn btn-sm" onClick={() => onChange([...rules, newRule() as AnyNumericRule])}>
          <Icon d={ICONS.plus} /> Add rule
        </button>
      </div>
    </div>
  );
}

export interface PartialRule { match: AnyNumericRule; fraction: string }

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
        <button type="button" className="btn btn-sm" onClick={() => onChange([...partial, { match: newRule() as AnyNumericRule, fraction: '1/2' }])}>
          <Icon d={ICONS.plus} /> Add partial-credit rule
        </button>
      </div>
    </div>
  );
}
