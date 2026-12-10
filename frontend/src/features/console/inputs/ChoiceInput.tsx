import type { McqDefinition } from '@/lib/types';
import { Markdown } from '@/components/Markdown';
import { type InputProps } from './types';

const LETTERS = 'ABCDEFGHIJ';

/** Single choice (radio list) and multiple select (checkbox list). */
export function ChoiceInput({ question, payload, disabled, onChange }: InputProps) {
  const options = (question.definition as McqDefinition).options ?? [];
  const multi = question.type === 'msq';
  const selected: string[] = !payload
    ? []
    : 'selected' in payload
      ? Array.isArray(payload.selected) ? payload.selected : [payload.selected]
      : [];

  return (
    <fieldset className="cbt-options">
      <legend className="sr-only">{multi ? 'Select all correct options' : 'Select one option'}</legend>
      {options.map((o, i) => {
        const checked = selected.includes(o.id);
        const label = o.label ?? LETTERS[i];
        return (
          <label key={o.id} className="cbt-opt" data-selected={checked} data-disabled={disabled}>
            <input
              type={multi ? 'checkbox' : 'radio'}
              name={`q-${question.key}`}
              checked={checked}
              disabled={disabled}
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
  );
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
