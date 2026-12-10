import { useEffect, useId, useRef, useState } from 'react';
import { Markdown } from '@/components/Markdown';
import type { MultiNumericalDefinition, NumericalDefinition, TextDefinition } from '@/lib/types';
import { validateNumeric } from '../logic/payload';
import { TYPING_DEBOUNCE_MS, type InputProps } from './types';

/**
 * Keeps the text the student is typing in local state (so autosave/refresh
 * never clobbers the caret), adopts external payload changes (Clear, stale
 * reconciliation), and never saves text that is not a valid number.
 */
function useDraft(initial: string, external: string) {
  const [text, setText] = useState(initial);
  const emitted = useRef(initial);
  useEffect(() => {
    // Server/clear changed the answer underneath us: show it.
    if (external !== emitted.current) {
      emitted.current = external;
      setText(external);
    }
  }, [external]);
  return { text, setText, emitted };
}

export function NumericInput({ question, payload, disabled, onChange }: InputProps) {
  const def = question.definition as NumericalDefinition & { answer_format_hint?: string };
  const external = payload && 'value' in payload && typeof payload.value === 'string' ? payload.value : '';
  const { text, setText, emitted } = useDraft(external, external);
  const errorId = useId();
  // Precision rules ("Give your answer to 3 significant figures.") when the question payload exposes a hint.
  const precisionHint = typeof def.answer_format_hint === 'string' && def.answer_format_hint.trim() ? def.answer_format_hint.trim() : null;
  const error = validateNumeric(text, !!def.integer_only);

  return (
    <div className="cbt-field">
      <label htmlFor={`${errorId}-in`}>Your answer</label>
      <div className="cbt-input-row">
        <input
          id={`${errorId}-in`}
          className="cbt-input"
          type="text"
          inputMode="decimal"
          autoComplete="off"
          spellCheck={false}
          value={text}
          disabled={disabled}
          aria-invalid={!!error}
          aria-describedby={error ? errorId : undefined}
          onChange={(e) => {
            const v = e.target.value;
            setText(v);
            if (validateNumeric(v, !!def.integer_only)) return; // invalid: do not save
            const trimmed = v.trim();
            emitted.current = trimmed;
            onChange(trimmed ? { value: trimmed } : null, TYPING_DEBOUNCE_MS);
          }}
        />
        {def.unit && <span className="cbt-unit"><Markdown source={def.unit} inline /></span>}
      </div>
      {error ? (
        <span id={errorId} className="cbt-ferror" role="alert">{error} This entry has not been saved.</span>
      ) : (
        <span className="cbt-hint">
          {precisionHint ?? (def.integer_only ? 'Whole number.' : 'Decimal numbers are accepted.')}
          {precisionHint && ' Type the number exactly as you want it read, including any trailing zeros.'}
        </span>
      )}
    </div>
  );
}

export function TextInput({ question, payload, disabled, onChange }: InputProps) {
  const def = question.definition as TextDefinition;
  const external = payload && 'value' in payload && typeof payload.value === 'string' ? payload.value : '';
  const { text, setText, emitted } = useDraft(external, external);
  const id = useId();
  const max = def.max_length;
  return (
    <div className="cbt-field">
      <label htmlFor={id}>Your answer</label>
      <input
        id={id}
        className="cbt-input"
        style={{ maxWidth: 520 }}
        type="text"
        autoComplete="off"
        value={text}
        maxLength={max}
        disabled={disabled}
        onChange={(e) => {
          const v = e.target.value;
          setText(v);
          emitted.current = v.trim();
          onChange(v.trim() ? { value: v } : null, TYPING_DEBOUNCE_MS);
        }}
      />
      {max ? <span className="cbt-hint tabular">{text.length} / {max} characters</span> : null}
    </div>
  );
}

export function MultiNumericalInput({ question, payload, disabled, onChange }: InputProps) {
  const def = question.definition as MultiNumericalDefinition;
  const external: Record<string, string> = payload && 'values' in payload ? payload.values : {};
  const [draft, setDraft] = useState<Record<string, string>>(external);
  const emitted = useRef(JSON.stringify(external));
  useEffect(() => {
    const ext = JSON.stringify(external);
    if (ext !== emitted.current) {
      emitted.current = ext;
      setDraft(external);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [payload]);
  const uid = useId();

  function update(id: string, v: string) {
    const next = { ...draft, [id]: v };
    setDraft(next);
    // Only valid entries are saved; an invalid field is saved as blank until fixed.
    const clean: Record<string, string> = {};
    for (const f of def.fields) clean[f.id] = validateNumeric(next[f.id] ?? '', false) ? '' : (next[f.id] ?? '').trim();
    emitted.current = JSON.stringify(clean);
    onChange(Object.values(clean).some(Boolean) ? { values: clean } : null, TYPING_DEBOUNCE_MS);
  }

  return (
    <div className="cbt-multi">
      {def.fields.map((f) => {
        const err = validateNumeric(draft[f.id] ?? '', false);
        return (
          <div key={f.id} className="cbt-field">
            <label htmlFor={`${uid}-${f.id}`}><Markdown source={f.label} inline /></label>
            <div className="cbt-input-row">
              <input
                id={`${uid}-${f.id}`}
                className="cbt-input"
                type="text"
                inputMode="decimal"
                autoComplete="off"
                spellCheck={false}
                value={draft[f.id] ?? ''}
                disabled={disabled}
                aria-invalid={!!err}
                onChange={(e) => update(f.id, e.target.value)}
              />
              {f.unit && <span className="cbt-unit">{f.unit}</span>}
            </div>
            {err && <span className="cbt-ferror" role="alert">{err} Not saved.</span>}
          </div>
        );
      })}
    </div>
  );
}
