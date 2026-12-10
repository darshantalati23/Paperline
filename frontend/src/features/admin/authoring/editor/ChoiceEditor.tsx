/** MCQ / MSQ option editor: stable ids, Markdown content, correct marks, accepted sets, assertion–reason template. */
import { useState } from 'react';
import { Checkbox } from '@/components/ui';
import { ASSERTION_REASON_OPTIONS, ASSERTION_REASON_SCAFFOLD, nextId } from '../defaults';
import { Icon, ICONS, RowButtons, arrayMove } from './common';
import { MarkdownField } from './MarkdownField';
import { SortableList } from './SortableList';

interface Option { id: string; content_md: string }
interface Props {
  multi: boolean;
  definition: Record<string, unknown>;
  answerKey: Record<string, unknown>;
  contentMd: string;
  onChange: (definition: Record<string, unknown>, answerKey: Record<string, unknown>) => void;
  onContent: (md: string) => void;
}

export function ChoiceEditor({ multi, definition, answerKey, contentMd, onChange, onContent }: Props) {
  const options = ((definition.options as Option[]) ?? []).map((o) => ({ ...o }));
  const correct = (answerKey.correct as string[]) ?? [];
  const sets = (answerKey.accepted_sets as string[][]) ?? [];
  const [confirmAR, setConfirmAR] = useState(false);

  const emit = (opts: Option[], nextCorrect = correct, nextSets = sets) => {
    const ids = new Set(opts.map((o) => o.id));
    const key: Record<string, unknown> = { ...answerKey, correct: nextCorrect.filter((c) => ids.has(c)) };
    if (multi) {
      const cleaned = nextSets.map((s) => s.filter((c) => ids.has(c)));
      if (cleaned.length) key.accepted_sets = cleaned;
      else delete key.accepted_sets;
    }
    onChange({ ...definition, options: opts }, key);
  };

  const toggleCorrect = (id: string) => {
    if (!multi) return emit(options, [id]);
    emit(options, correct.includes(id) ? correct.filter((c) => c !== id) : [...correct, id]);
  };

  const applyTemplate = () => {
    const opts = ASSERTION_REASON_OPTIONS.map((content_md, i) => ({ id: 'abcd'[i], content_md }));
    onChange({ ...definition, options: opts }, { ...answerKey, correct: [] });
    if (!contentMd.trim()) onContent(ASSERTION_REASON_SCAFFOLD);
    setConfirmAR(false);
  };
  const hasOptionText = options.some((o) => o.content_md.trim());

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-soft">
          {multi ? 'Tick every correct option.' : 'Select the one correct option.'} Ids are fixed; students see their own letters.
        </p>
        {!multi && (
          confirmAR ? (
            <span className="inline-flex items-center gap-2 text-sm" role="group" aria-label="Confirm replacing options">
              Replace the four options?
              <button type="button" className="btn btn-sm btn-primary" onClick={applyTemplate}>Replace</button>
              <button type="button" className="btn btn-sm" onClick={() => setConfirmAR(false)}>Cancel</button>
            </span>
          ) : (
            <button type="button" className="btn btn-sm" onClick={() => (hasOptionText ? setConfirmAR(true) : applyTemplate())}>
              Use assertion–reason template
            </button>
          )
        )}
      </div>

      <SortableList
        noun="option"
        items={options}
        onReorder={(next) => emit(next)}
        render={(opt, i, handle) => {
          const isCorrect = correct.includes(opt.id);
          return (
            <div className={`au-opt ${isCorrect ? 'correct' : ''}`}>
              <div className="flex items-center gap-1 pt-0.5">
                {handle}
                <input
                  type={multi ? 'checkbox' : 'radio'}
                  name="correct-option"
                  checked={isCorrect}
                  aria-label={`Option ${opt.id.toUpperCase()} is correct`}
                  onChange={() => toggleCorrect(opt.id)}
                />
              </div>
              <span className="au-opt-id" aria-hidden="true">{opt.id}</span>
              <MarkdownField
                compact
                showLabel={false}
                label={`Option ${opt.id.toUpperCase()} content`}
                rows={2}
                value={opt.content_md}
                placeholder={`Option ${opt.id.toUpperCase()}`}
                onChange={(v) => emit(options.map((o, j) => (j === i ? { ...o, content_md: v } : o)))}
              />
              <RowButtons
                noun={`option ${opt.id.toUpperCase()}`}
                index={i}
                count={options.length}
                onMove={(to) => emit(arrayMove(options, i, to))}
                canRemove={options.length > 2}
                onRemove={() => emit(options.filter((_, j) => j !== i))}
              />
            </div>
          );
        }}
      />

      <div>
        <button
          type="button"
          className="btn btn-sm"
          disabled={options.length >= 10}
          onClick={() => emit([...options, { id: nextId(options.map((o) => o.id)), content_md: '' }])}
        >
          <Icon d={ICONS.plus} /> Add option
        </button>
        {options.length >= 10 && <span className="ml-2 text-xs text-mute">At most 10 options.</span>}
      </div>

      {multi && (
        <SelectionLimits
          definition={definition}
          optionCount={options.length}
          correctCount={correct.length}
          onChange={(d) => onChange(d, answerKey)}
        />
      )}

      {multi && (
        <fieldset className="grid gap-2 rounded-[5px] border border-line p-3">
          <legend className="px-1 text-sm font-medium">Other fully correct combinations (optional)</legend>
          <p className="text-xs text-mute">
            Use when more than one exact selection earns full marks, for example when a question was reworded after a challenge.
          </p>
          {sets.map((s, si) => (
            <div key={si} className="flex flex-wrap items-center gap-3 rounded border border-line bg-white px-2 py-1.5">
              <span className="text-xs font-medium text-soft">Set {si + 1}</span>
              {options.map((o) => (
                <Checkbox
                  key={o.id}
                  label={o.id.toUpperCase()}
                  checked={s.includes(o.id)}
                  onChange={(on) => emit(options, correct, sets.map((x, j) => (j === si ? (on ? [...x, o.id] : x.filter((c) => c !== o.id)) : x)))}
                />
              ))}
              <button type="button" className="btn btn-sm btn-quiet ml-auto" aria-label={`Remove accepted set ${si + 1}`} onClick={() => emit(options, correct, sets.filter((_, j) => j !== si))}>
                Remove
              </button>
            </div>
          ))}
          <div>
            <button type="button" className="btn btn-sm" onClick={() => emit(options, correct, [...sets, []])}>
              <Icon d={ICONS.plus} /> Add accepted set
            </button>
          </div>
        </fieldset>
      )}
    </div>
  );
}

/** Optional min/max number of options a student may select (stored as definition.min_selections / max_selections). */
function SelectionLimits({ definition, optionCount, correctCount, onChange }: {
  definition: Record<string, unknown>; optionCount: number; correctCount: number; onChange: (d: Record<string, unknown>) => void;
}) {
  const min = definition.min_selections as number | undefined;
  const max = definition.max_selections as number | undefined;
  const set = (key: 'min_selections' | 'max_selections', text: string) => {
    const next = { ...definition };
    if (text === '') delete next[key];
    else next[key] = Number(text);
    onChange(next);
  };
  const problems: string[] = [];
  if (max != null && max > optionCount) problems.push(`The maximum cannot exceed the number of options (${optionCount}).`);
  if (min != null && max != null && min > max) problems.push('The minimum cannot exceed the maximum.');
  if (max != null && max < correctCount) problems.push(`More options are marked correct (${correctCount}) than the maximum allows, so full marks are unreachable unless an accepted set fits.`);
  if (min != null && min > correctCount && correctCount > 0) problems.push(`Fewer options are marked correct (${correctCount}) than the minimum requires.`);
  return (
    <fieldset className="grid gap-2 rounded-[5px] border border-line p-3">
      <legend className="px-1 text-sm font-medium">Selection limits (optional)</legend>
      <p className="text-xs text-mute">
        Limit how many options a student may choose, for example &ldquo;choose at most 2&rdquo;. Answers above the maximum are rejected when the
        student saves them. Answers below the minimum are accepted and marked like any other answer; the minimum is shown to the student as guidance.
      </p>
      <div className="flex flex-wrap items-end gap-4">
        <label className="field" style={{ width: 130 }}>
          <span className="field-label">At least</span>
          <input className="input" type="number" min={1} max={optionCount} value={min ?? ''} aria-label="Minimum selections" onChange={(e) => set('min_selections', e.target.value)} />
        </label>
        <label className="field" style={{ width: 130 }}>
          <span className="field-label">At most</span>
          <input className="input" type="number" min={1} max={optionCount} value={max ?? ''} aria-label="Maximum selections" onChange={(e) => set('max_selections', e.target.value)} />
        </label>
      </div>
      {problems.map((m) => <p key={m} className="field-error" role="alert">{m}</p>)}
    </fieldset>
  );
}
