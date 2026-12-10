import { useState } from 'react';
import { SelectField, TextField } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import type { Catalogue } from '../catalogue';
import { DIFFICULTIES } from '../types';
import { VERIFICATION_LABELS, bankApi, type BulkAction, type BulkResult, type Verification } from './bankApi';

const ACTIONS: { value: BulkAction; label: string }[] = [
  { value: 'set_preset', label: 'Set grading preset' },
  { value: 'set_difficulty', label: 'Set difficulty' },
  { value: 'add_topics', label: 'Add topics' },
  { value: 'remove_topics', label: 'Remove topics' },
  { value: 'set_estimated_time', label: 'Set estimated time' },
  { value: 'set_verification', label: 'Set verification status' },
  { value: 'duplicate', label: 'Duplicate' },
  { value: 'archive', label: 'Archive' },
  { value: 'unarchive', label: 'Restore from archive' },
];

const splitTopics = (text: string) => text.split(',').map((t) => t.trim()).filter(Boolean);

/** Toolbar for the ticked rows of the bank: one action, one value, per-question results. */
export function BulkBar({
  selected, catalogue, topics, onClear, onDone,
}: {
  selected: string[];
  catalogue: Catalogue | null;
  topics: string[];
  onClear: () => void;
  onDone: () => void;
}) {
  const [action, setAction] = useState<BulkAction>('set_difficulty');
  const [preset, setPreset] = useState('');
  const [difficulty, setDifficulty] = useState('easy');
  const [topicText, setTopicText] = useState('');
  const [seconds, setSeconds] = useState('');
  const [status, setStatus] = useState<Verification>('verified');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<BulkResult | null>(null);

  const needsValue = ['set_preset', 'add_topics', 'remove_topics'].includes(action);
  const valueReady = action === 'set_preset' ? Boolean(preset) : needsValue ? splitTopics(topicText).length > 0 : true;

  const valueFor = (): unknown => {
    switch (action) {
      case 'set_preset': return preset;
      case 'set_difficulty': return difficulty === 'none' ? '' : difficulty;
      case 'add_topics': case 'remove_topics': return splitTopics(topicText);
      case 'set_estimated_time': return seconds.trim() === '' ? null : Number(seconds);
      case 'set_verification': return { status, note };
      default: return undefined;
    }
  };

  const apply = async () => {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const res = await bankApi.bulk(selected, action, valueFor());
      setResult(res);
      if (res.applied) onDone();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const failures = result?.results.filter((r) => !r.ok) ?? [];
  return (
    <section className="sticky bottom-2 z-10 mb-3 rounded-[8px] border border-forest bg-sheet p-3 shadow-md" aria-label="Actions for selected questions">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-medium" role="status">{selected.length} {selected.length === 1 ? 'question' : 'questions'} selected</p>
        <button type="button" className="btn btn-sm btn-quiet" onClick={onClear}>Clear selection</button>
      </div>
      <div className="grid items-end gap-3 sm:grid-cols-2 lg:grid-cols-[1.3fr_2fr_auto]">
        <SelectField label="Action" value={action} onChange={(e) => { setAction(e.target.value as BulkAction); setResult(null); }}>
          {ACTIONS.map((a) => <option key={a.value} value={a.value}>{a.label}</option>)}
        </SelectField>
        <div className="min-w-0">
          {action === 'set_preset' && (
            <SelectField label="Grading preset" value={preset} onChange={(e) => setPreset(e.target.value)} hint="Only presets that suit every selected question type are accepted.">
              <option value="">Choose a preset…</option>
              {catalogue?.presets.filter((p) => !p.archived && p.latest_version != null).map((p) => <option key={p.key} value={`${p.key}@${p.latest_version}`}>{p.name}</option>)}
            </SelectField>
          )}
          {action === 'set_difficulty' && (
            <SelectField label="Difficulty" value={difficulty} onChange={(e) => setDifficulty(e.target.value)}>
              {DIFFICULTIES.map((d) => <option key={d.value || 'none'} value={d.value || 'none'}>{d.label}</option>)}
            </SelectField>
          )}
          {(action === 'add_topics' || action === 'remove_topics') && (
            <>
              <TextField label="Topics (comma separated)" value={topicText} onChange={(e) => setTopicText(e.target.value)} list="bulk-topics" maxLength={400} />
              <datalist id="bulk-topics">{topics.map((t) => <option key={t} value={t} />)}</datalist>
            </>
          )}
          {action === 'set_estimated_time' && (
            <TextField label="Seconds per question" type="number" min={0} max={36000} value={seconds} onChange={(e) => setSeconds(e.target.value)} hint="Leave empty to clear the estimate." />
          )}
          {action === 'set_verification' && (
            <div className="grid gap-2 sm:grid-cols-[auto_1fr]">
              <SelectField label="Status" value={status} onChange={(e) => setStatus(e.target.value as Verification)}>
                {Object.entries(VERIFICATION_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </SelectField>
              <TextField label="Note (optional)" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
            </div>
          )}
          {['duplicate', 'archive', 'unarchive'].includes(action) && (
            <p className="pb-2 text-sm text-soft">
              {action === 'duplicate' ? 'Creates an independent, unverified copy of each selected question.' : action === 'archive' ? 'Archived questions are hidden from the bank and the picker; papers that use them are not changed.' : 'Makes the questions visible again.'}
            </p>
          )}
        </div>
        <button type="button" className="btn btn-primary" disabled={busy || !valueReady} onClick={() => void apply()}>{busy ? 'Applying…' : 'Apply'}</button>
      </div>
      {error && <div className="notice notice-danger mt-3" role="alert">{error}</div>}
      {result && (
        <div className={`notice mt-3 ${result.applied ? 'notice-success' : 'notice-danger'}`} role="status">
          {result.applied
            ? <>Done: {result.succeeded} changed{failures.length ? `, ${failures.length} could not be changed` : ''}.</>
            : <>Nothing was changed because {failures.length} {failures.length === 1 ? 'question' : 'questions'} could not be updated.</>}
          {failures.length > 0 && (
            <ul className="mt-1 list-disc pl-5 text-sm">
              {failures.slice(0, 6).map((f) => <li key={f.id}>{f.message ?? f.code}</li>)}
              {failures.length > 6 && <li>and {failures.length - 6} more</li>}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
