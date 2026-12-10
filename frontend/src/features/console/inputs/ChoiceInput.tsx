import type { McqDefinition, PaperQuestion } from '@/lib/types';
import { Markdown } from '@/components/Markdown';
import { type InputProps } from './types';

const LETTERS = 'ABCDEFGHIJ';

/** MSQ selection limits (`definition.min_selections` / `max_selections`), when the question sets them. */
export function selectionLimits(q: PaperQuestion): { min: number | null; max: number | null } {
  const d = q.definition as { min_selections?: unknown; max_selections?: unknown };
  const num = (v: unknown) => (typeof v === 'number' && Number.isInteger(v) && v > 0 ? v : null);
  return { min: num(d?.min_selections), max: num(d?.max_selections) };
}

/** Single choice (radio list) and multiple select (checkbox list). */
export function ChoiceInput({ question, payload, disabled, onChange }: InputProps) {
  const options = (question.definition as McqDefinition).options ?? [];
  const multi = question.type === 'msq';
  const selected: string[] = !payload
    ? []
    : 'selected' in payload
      ? Array.isArray(payload.selected) ? payload.selected : [payload.selected]
      : [];
  const { min, max } = multi ? selectionLimits(question) : { min: null, max: null };
  const atMax = max !== null && selected.length >= max;
  const belowMin = min !== null && selected.length > 0 && selected.length < min;

  return (
    <>
      <fieldset className="cbt-options" aria-describedby={multi && (min !== null || max !== null) ? `sel-hint-${question.key}` : undefined}>
        <legend className="sr-only">{multi ? 'Select all correct options' : 'Select one option'}</legend>
        {options.map((o, i) => {
          const checked = selected.includes(o.id);
          const label = o.label ?? LETTERS[i];
          // Past the maximum, unchecked boxes are disabled (checked ones stay clickable so the choice can be changed).
          const blocked = !disabled && atMax && !checked;
          return (
            <label key={o.id} className="cbt-opt" data-selected={checked} data-disabled={disabled || blocked}>
              <input
                type={multi ? 'checkbox' : 'radio'}
                name={`q-${question.key}`}
                checked={checked}
                disabled={disabled || blocked}
                onChange={() => {
                  if (multi) {
                    const next = checked ? selected.filter((s) => s !== o.id) : [...selected, o.id];
                    // keep the authored/shuffled option order in the payload for stable comparisons
                    const ordered = options.map((x) => x.id).filter((id) => next.includes(id));
                    onChange(ordered.length ? { selected: ordered } : null);
                  } else onChange({ selected: o.id });
                }}
                // No aria-label: the wrapping <label> gives the accessible name
                // "B. <option text>", so screen-reader users hear the content too.
              />
              <span className="cbt-opt-label">{label}.</span>
              <span className="cbt-opt-body"><Markdown source={o.content_md} /></span>
            </label>
          );
        })}
      </fieldset>
      {multi && (min !== null || max !== null) && (
        <p id={`sel-hint-${question.key}`} className={`cbt-hint cbt-selhint ${atMax || belowMin ? 'is-notice' : ''}`} role="status">
          {selectionHint(selected.length, min, max)}
        </p>
      )}
    </>
  );
}

export function selectionHint(count: number, min: number | null, max: number | null): string {
  const parts: string[] = [];
  if (min !== null && max !== null) parts.push(`Select between ${min} and ${max} options.`);
  else if (max !== null) parts.push(`Select at most ${max} ${max === 1 ? 'option' : 'options'}.`);
  else if (min !== null) parts.push(`Select at least ${min} ${min === 1 ? 'option' : 'options'}.`);
  parts.push(`${count} selected.`);
  if (max !== null && count >= max) parts.push('The maximum is reached: clear a selection to choose another option.');
  else if (min !== null && count > 0 && count < min) parts.push(`Select ${min - count} more to reach the minimum.`);
  return parts.join(' ');
}

export function TrueFalseInput({ question, payload, disabled, onChange }: InputProps) {
  const value = payload && 'value' in payload && typeof payload.value === 'boolean' ? payload.value : null;
  return (
    <fieldset className="cbt-options">
      <legend className="sr-only">True or false</legend>
      {[true, false].map((v) => (
        <label key={String(v)} className="cbt-opt" data-selected={value === v} data-disabled={disabled}>
          <input type="radio" name={`q-${question.key}`} checked={value === v} disabled={disabled} onChange={() => onChange({ value: v })} />
          <span className="cbt-opt-body">{v ? 'True' : 'False'}</span>
        </label>
      ))}
    </fieldset>
  );
}
