/** Editors for true/false, numerical, short text, matching, ordering and multi-numerical questions. */
import { Checkbox, TextField } from '@/components/ui';
import { newRule, nextId } from '../defaults';
import { Icon, ICONS, RowButtons, arrayMove } from './common';
import { MarkdownField } from './MarkdownField';
import { SortableList } from './SortableList';
import { PartialRules, RuleList, type AnyNumericRule, type PartialRule } from './NumericRules';

interface EditorProps {
  definition: Record<string, unknown>;
  answerKey: Record<string, unknown>;
  onChange: (definition: Record<string, unknown>, answerKey: Record<string, unknown>) => void;
}

// --- True / false ---------------------------------------------------------------------

export function TrueFalseEditor({ answerKey, definition, onChange }: EditorProps) {
  const value = answerKey.correct === true ? 'true' : answerKey.correct === false ? 'false' : '';
  return (
    <fieldset className="flex gap-6">
      <legend className="field-label mb-1">Correct answer</legend>
      {(['true', 'false'] as const).map((v) => (
        <label key={v} className="flex items-center gap-2 text-sm">
          <input type="radio" name="tf" checked={value === v} onChange={() => onChange(definition, { ...answerKey, correct: v === 'true' })} />
          {v === 'true' ? 'True' : 'False'}
        </label>
      ))}
    </fieldset>
  );
}

// --- Numerical --------------------------------------------------------------------------

export function NumericalEditor({ definition, answerKey, onChange }: EditorProps) {
  const accepted = (answerKey.accepted as AnyNumericRule[]) ?? [];
  const partial = (answerKey.partial as PartialRule[]) ?? [];
  const setKey = (patch: Record<string, unknown>) => {
    const next: Record<string, unknown> = { ...answerKey, ...patch };
    if (Array.isArray(next.partial) && next.partial.length === 0) delete next.partial;
    onChange(definition, next);
  };
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-end gap-4">
        <TextField
          label="Unit (optional)"
          className="w-40"
          value={(definition.unit as string) ?? ''}
          onChange={(e) => {
            const d: Record<string, unknown> = { ...definition, unit: e.target.value };
            if (!e.target.value) delete d.unit;
            onChange(d, answerKey);
          }}
        />
        <div className="pb-1.5">
          <Checkbox label="Integer answers only" checked={Boolean(definition.integer_only)} onChange={(v) => onChange({ ...definition, integer_only: v }, answerKey)} />
        </div>
      </div>
      <div>
        <h4 className="au-section-title mb-1">Accepted answers</h4>
        <p className="mb-2 text-xs text-mute">
          Any matching rule earns full marks. Use <strong>Significant figures</strong> or <strong>Decimal places</strong> when the way the
          number is written matters (a trailing zero counts as typed). Checks run in this order: accepted rules, then the partial-credit rules below.
        </p>
        <RuleList label="Accepted rule" rules={accepted} onChange={(r) => setKey({ accepted: r })} />
      </div>
      <div>
        <h4 className="au-section-title mb-1">Partial credit (optional)</h4>
        <p className="mb-2 text-xs text-mute">
          Values that earn a fraction of the full marks, such as a nearby range or the right value written with the wrong precision.
          Rules are tried top to bottom and the first match decides, so list the most specific one first.
        </p>
        <PartialRules partial={partial} onChange={(p) => setKey({ partial: p })} />
      </div>
    </div>
  );
}

// --- Short text ----------------------------------------------------------------------------

export function TextEditor({ definition, answerKey, onChange }: EditorProps) {
  const accepted = (answerKey.accepted as string[]) ?? [];
  const setAccepted = (a: string[]) => onChange(definition, { ...answerKey, accepted: a });
  return (
    <div className="grid gap-3">
      <div className="grid gap-2">
        <h4 className="au-section-title">Accepted answers</h4>
        {accepted.map((a, i) => (
          <div key={i} className="flex items-center gap-2">
            <input className="input" aria-label={`Accepted answer ${i + 1}`} value={a} onChange={(e) => setAccepted(accepted.map((x, j) => (j === i ? e.target.value : x)))} />
            <RowButtons noun={`accepted answer ${i + 1}`} index={i} count={accepted.length} onRemove={() => setAccepted(accepted.filter((_, j) => j !== i))} canRemove={accepted.length > 1} />
          </div>
        ))}
        <div><button type="button" className="btn btn-sm" onClick={() => setAccepted([...accepted, ''])}><Icon d={ICONS.plus} /> Add accepted answer</button></div>
      </div>
      <div className="flex flex-wrap gap-x-6 gap-y-2">
        <Checkbox label="Case sensitive" checked={Boolean(answerKey.case_sensitive)} onChange={(v) => onChange(definition, { ...answerKey, case_sensitive: v })} />
        <Checkbox label="Ignore extra spaces" checked={answerKey.normalize_whitespace !== false} onChange={(v) => onChange(definition, { ...answerKey, normalize_whitespace: v })} />
        <TextField
          label="Maximum length"
          type="number"
          min={1}
          max={10000}
          className="w-36"
          value={String(definition.max_length ?? '')}
          onChange={(e) => onChange({ ...definition, max_length: e.target.value ? Number(e.target.value) : undefined }, answerKey)}
        />
      </div>
    </div>
  );
}

// --- Matching ---------------------------------------------------------------------------------

interface Item { id: string; content_md: string }

export function MatchingEditor({ definition, answerKey, onChange }: EditorProps) {
  const left = (definition.left as Item[]) ?? [];
  const right = (definition.right as Item[]) ?? [];
  const pairs = (answerKey.pairs as Record<string, string>) ?? {};

  const emit = (l: Item[], r: Item[], p = pairs) => {
    const rightIds = new Set(r.map((x) => x.id));
    const clean: Record<string, string> = {};
    for (const li of l) if (p[li.id] && rightIds.has(p[li.id])) clean[li.id] = p[li.id];
    onChange({ ...definition, left: l, right: r }, { ...answerKey, pairs: clean });
  };
  const column = (side: 'left' | 'right') => {
    const list = side === 'left' ? left : right;
    const prefix = side === 'left' ? 'l' : 'r';
    const set = (next: Item[]) => (side === 'left' ? emit(next, right) : emit(left, next));
    return (
      <div className="grid gap-2 content-start">
        <h4 className="au-section-title">{side === 'left' ? 'Left column' : 'Right column'}</h4>
        {list.map((it, i) => (
          <div key={it.id} className="au-row items-start">
            <span className="au-opt-id w-8 shrink-0" aria-hidden="true">{it.id}</span>
            <div className="min-w-0 flex-1">
              <MarkdownField compact showLabel={false} rows={2} label={`${side === 'left' ? 'Left' : 'Right'} item ${i + 1}`} value={it.content_md} onChange={(v) => set(list.map((x, j) => (j === i ? { ...x, content_md: v } : x)))} />
            </div>
            <RowButtons noun={`${side} item ${i + 1}`} index={i} count={list.length} onMove={(to) => set(arrayMove(list, i, to))} canRemove={list.length > 2} onRemove={() => set(list.filter((_, j) => j !== i))} />
          </div>
        ))}
        <div>
          <button type="button" className="btn btn-sm" disabled={list.length >= 10} onClick={() => set([...list, { id: nextId(list.map((x) => x.id), prefix), content_md: '' }])}>
            <Icon d={ICONS.plus} /> Add {side} item
          </button>
        </div>
      </div>
    );
  };
  const used = new Set(Object.values(pairs));
  return (
    <div className="grid gap-4">
      <div className="grid gap-4 md:grid-cols-2">{column('left')}{column('right')}</div>
      <fieldset className="grid gap-2 rounded-[5px] border border-line p-3">
        <legend className="px-1 text-sm font-medium">Correct pairs</legend>
        {left.map((l, i) => (
          <label key={l.id} className="flex flex-wrap items-center gap-2 text-sm">
            <span className="w-20 shrink-0 font-medium">Left {i + 1} ({l.id})</span>
            <span aria-hidden="true">matches</span>
            <select className="select" style={{ width: 200 }} value={pairs[l.id] ?? ''} aria-label={`Right item matching left item ${i + 1}`} onChange={(e) => emit(left, right, { ...pairs, [l.id]: e.target.value })}>
              <option value="">Choose…</option>
              {right.map((r, j) => (
                <option key={r.id} value={r.id} disabled={used.has(r.id) && pairs[l.id] !== r.id}>
                  Right {j + 1} ({r.id})
                </option>
              ))}
            </select>
          </label>
        ))}
        <p className="text-xs text-mute">Each right item can be used once; add extra right items as distractors.</p>
      </fieldset>
    </div>
  );
}

// --- Ordering -----------------------------------------------------------------------------------

export function OrderingEditor({ definition, onChange, answerKey }: EditorProps) {
  const items = (definition.items as Item[]) ?? [];
  // The list order *is* the correct order; students always see it scrambled.
  const emit = (next: Item[]) => onChange({ ...definition, items: next }, { ...answerKey, order: next.map((i) => i.id) });
  return (
    <div className="grid gap-2">
      <p className="text-sm text-soft">List the items in their <strong>correct order</strong>. Students always see them shuffled.</p>
      <SortableList
        noun="item"
        items={items}
        onReorder={emit}
        render={(it, i, handle) => (
          <div className="au-opt" style={{ gridTemplateColumns: 'auto 22px minmax(0,1fr) auto' }}>
            <div className="pt-0.5">{handle}</div>
            <span className="au-opt-id" aria-label={`Position ${i + 1}`}>{i + 1}</span>
            <MarkdownField compact showLabel={false} rows={2} label={`Item ${i + 1}`} value={it.content_md} onChange={(v) => emit(items.map((x, j) => (j === i ? { ...x, content_md: v } : x)))} />
            <RowButtons noun={`item ${i + 1}`} index={i} count={items.length} onMove={(to) => emit(arrayMove(items, i, to))} canRemove={items.length > 2} onRemove={() => emit(items.filter((_, j) => j !== i))} />
          </div>
        )}
      />
      <div>
        <button type="button" className="btn btn-sm" disabled={items.length >= 10} onClick={() => emit([...items, { id: nextId(items.map((x) => x.id), 'i'), content_md: '' }])}>
          <Icon d={ICONS.plus} /> Add item
        </button>
      </div>
    </div>
  );
}

// --- Multiple numerical fields ------------------------------------------------------------------------

interface Field { id: string; label: string; unit?: string }

export function MultiNumericalEditor({ definition, answerKey, onChange }: EditorProps) {
  const fields = (definition.fields as Field[]) ?? [];
  const keyFields = (answerKey.fields as Record<string, { accepted: AnyNumericRule[] }>) ?? {};
  const emit = (next: Field[], keys = keyFields) => {
    const clean: Record<string, { accepted: AnyNumericRule[] }> = {};
    for (const f of next) clean[f.id] = keys[f.id] ?? { accepted: [newRule() as AnyNumericRule] };
    onChange({ ...definition, fields: next }, { ...answerKey, fields: clean });
  };
  return (
    <div className="grid gap-3">
      {fields.map((f, i) => (
        <fieldset key={f.id} className="grid gap-2 rounded-[5px] border border-line bg-white p-3">
          <legend className="px-1 text-sm font-medium">Field {i + 1} <span className="text-mute">({f.id})</span></legend>
          <div className="flex flex-wrap items-end gap-3">
            <TextField label="Label" className="w-40" value={f.label} onChange={(e) => emit(fields.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)))} />
            <TextField
              label="Unit (optional)"
              className="w-32"
              value={f.unit ?? ''}
              onChange={(e) => emit(fields.map((x, j) => (j === i ? { ...x, unit: e.target.value || undefined } : x)))}
            />
            <span className="ml-auto pb-0.5"><RowButtons noun={`field ${i + 1}`} index={i} count={fields.length} onMove={(to) => emit(arrayMove(fields, i, to))} canRemove={fields.length > 1} onRemove={() => emit(fields.filter((_, j) => j !== i))} /></span>
          </div>
          <RuleList
            label={`Field ${i + 1} rule`}
            rules={keyFields[f.id]?.accepted ?? []}
            onChange={(r) => emit(fields, { ...keyFields, [f.id]: { accepted: r } })}
          />
        </fieldset>
      ))}
      <div>
        <button type="button" className="btn btn-sm" disabled={fields.length >= 10} onClick={() => emit([...fields, { id: nextId(fields.map((x) => x.id), 'f'), label: '' }])}>
          <Icon d={ICONS.plus} /> Add field
        </button>
      </div>
    </div>
  );
}
