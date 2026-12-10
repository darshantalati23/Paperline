import { useState } from 'react';
import { Checkbox, SelectField, TextField } from '@/components/ui';
import { QUESTION_TYPE_LABELS } from '@/lib/types';
import { QUESTION_TYPES } from '../builder/Dialogs';
import type { Catalogue } from '../catalogue';
import { DIFFICULTIES } from '../types';
import { SORTS, SOURCE_LABELS, VERIFICATION_LABELS, activeAdvancedCount, type BankFilters } from './bankApi';

const TRI = (yes: string, no: string) => (
  <>
    <option value="">Any</option>
    <option value="1">{yes}</option>
    <option value="0">{no}</option>
  </>
);

/** Search box, the everyday filters and a collapsible set of advanced filters. */
export function BankFilterBar({
  filters, topics, catalogue, onChange, onReset,
}: {
  filters: BankFilters;
  topics: string[];
  catalogue: Catalogue | null;
  onChange: (patch: Partial<BankFilters>) => void;
  onReset: () => void;
}) {
  const advanced = activeAdvancedCount(filters);
  const [more, setMore] = useState(advanced > 0);
  const set = (key: keyof BankFilters) => (e: { target: { value: string } }) => onChange({ [key]: e.target.value } as Partial<BankFilters>);
  return (
    <form className="mb-4 grid gap-3" role="search" aria-label="Filter questions" onSubmit={(e) => e.preventDefault()}>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[2fr_1fr_1fr_1fr_1.4fr]">
        <TextField label="Search" type="search" value={filters.q} placeholder="Title, text or external ID" onChange={set('q')} />
        <SelectField label="Type" value={filters.type} onChange={set('type')}>
          <option value="">All</option>
          {QUESTION_TYPES.map((t) => <option key={t} value={t}>{QUESTION_TYPE_LABELS[t]}</option>)}
        </SelectField>
        <SelectField label="Difficulty" value={filters.difficulty} onChange={set('difficulty')}>
          <option value="">All</option>
          {DIFFICULTIES.filter((d) => d.value).map((d) => <option key={d.value} value={d.value}>{d.label}</option>)}
        </SelectField>
        <SelectField label="Topic" value={filters.topic} onChange={set('topic')}>
          <option value="">All</option>
          {topics.map((t) => <option key={t} value={t}>{t}</option>)}
        </SelectField>
        <SelectField label="Grading preset" value={filters.preset} onChange={set('preset')}>
          <option value="">All</option>
          {catalogue?.presets.map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}
        </SelectField>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[1.2fr_1.2fr_auto_auto]">
        <SelectField label="Verification" value={filters.verification} onChange={set('verification')}>
          <option value="">Any status</option>
          {Object.entries(VERIFICATION_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </SelectField>
        <SelectField label="Sort by" value={filters.sort} onChange={set('sort')}>
          {SORTS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
        </SelectField>
        <div className="flex items-end pb-1.5"><Checkbox label="Show archived" checked={filters.archived} onChange={(archived) => onChange({ archived })} /></div>
        <div className="flex items-end gap-2">
          <button type="button" className="btn btn-sm" aria-expanded={more} aria-controls="bank-advanced" onClick={() => setMore((m) => !m)}>
            {more ? 'Fewer filters' : 'More filters'}{advanced > 0 && !more ? ` (${advanced})` : ''}
          </button>
          <button type="button" className="btn btn-sm btn-quiet" onClick={onReset}>Clear</button>
        </div>
      </div>
      {more && (
        <div id="bank-advanced" className="grid gap-3 rounded-[6px] border border-line bg-sheet p-3 sm:grid-cols-2 lg:grid-cols-4">
          <SelectField label="Source" value={filters.source} onChange={set('source')}>
            <option value="">Any source</option>
            {Object.entries(SOURCE_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </SelectField>
          <SelectField label="Image" value={filters.has_image} onChange={set('has_image')}>{TRI('Has an image', 'No image')}</SelectField>
          <SelectField label="Solution" value={filters.has_solution} onChange={set('has_solution')}>{TRI('Has a solution', 'No solution')}</SelectField>
          <SelectField label="Used in an exam" value={filters.in_exam} onChange={set('in_exam')}>{TRI('In an exam', 'Not in any exam')}</SelectField>
          <SelectField label="Duplicates" value={filters.duplicates} onChange={set('duplicates')}>{TRI('Possible duplicates only', 'Without duplicates')}</SelectField>
          <TextField label="External ID starts with" value={filters.external_prefix} maxLength={100} onChange={set('external_prefix')} placeholder="e.g. phy-" />
          <TextField label="Updated from" type="date" value={filters.updated_after} onChange={set('updated_after')} />
          <TextField label="Updated before" type="date" value={filters.updated_before} onChange={set('updated_before')} />
        </div>
      )}
    </form>
  );
}
