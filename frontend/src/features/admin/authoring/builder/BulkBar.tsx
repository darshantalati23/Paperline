/**
 * Bulk editing of the selected questions: paper actions (move, remove, pin, variant, duplicate) go to
 * `POST exams/{id}/items/bulk`; question properties (preset, difficulty, topics, time) to
 * `POST questions/bulk`. Per-item outcomes are listed until dismissed.
 */
import { useEffect, useState } from 'react';
import { Dialog } from '@/components/Dialog';
import { Checkbox, ErrorNotice, SelectField, TextField } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { useCatalogue } from '../catalogue';
import { bankApi, type BulkAction, type BulkResult } from '../bank/bankApi';
import { questionApi } from '../client';
import { DIFFICULTIES } from '../types';

export interface ResultLine { id: string; label: string; ok: boolean; message?: string }

export function BulkBar({
  count, total, targets, busy, results, notices, onClear, onSelectAll, onMove, onPin, onRemove, onDuplicate, onVariant, onProps, onDismiss,
}: {
  count: number; total: number; targets: { id: string; label: string }[]; busy: boolean;
  results: ResultLine[] | null; notices: string[];
  onClear: () => void; onSelectAll: () => void; onMove: (nodeId: string) => void; onPin: (pin: boolean) => void;
  onRemove: () => void; onDuplicate: () => void; onVariant: (key: string) => void; onProps: () => void; onDismiss: () => void;
}) {
  const [variant, setVariant] = useState('');
  const failed = results?.filter((r) => !r.ok) ?? [];
  if (count === 0 && !results && notices.length === 0) return null;
  return (
    <div className="au-bulk border-b border-line bg-forest-tint px-3 py-2" role="region" aria-label="Bulk actions">
      {count > 0 && (
        <>
          <div className="flex items-center gap-2 text-sm">
            <strong className="tabular" aria-live="polite">{count} selected</strong>
            <button type="button" className="btn btn-sm btn-quiet" onClick={onClear}>Clear</button>
            {count < total && <button type="button" className="btn btn-sm btn-quiet" onClick={onSelectAll}>Select all {total}</button>}
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-1" role="toolbar" aria-label="Actions for the selected questions">
            <select className="select !h-7 !w-auto max-w-[150px] !text-xs" aria-label="Move selected questions to" value="" disabled={busy} onChange={(e) => e.target.value && onMove(e.target.value)}>
              <option value="">Move to…</option>
              {targets.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
            </select>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => onPin(true)} title="Always delivered, and kept at its authored position when shuffling">Pin</button>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => onPin(false)}>Unpin</button>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={onDuplicate} title="Copies the questions; each copy is placed after its original">Duplicate</button>
            <button type="button" className="btn btn-sm btn-danger" disabled={busy} onClick={onRemove}>Remove</button>
          </div>
          <form className="mt-1.5 flex items-center gap-1" onSubmit={(e) => { e.preventDefault(); onVariant(variant.trim()); }}>
            <input className="input !h-7 !w-28 !text-xs" aria-label="Variant key for the selected questions" placeholder="Variant key" maxLength={40} value={variant} onChange={(e) => setVariant(e.target.value)} />
            <button type="submit" className="btn btn-sm" disabled={busy || !variant.trim()} title="Questions sharing a key are alternatives inside a pool: one is delivered">Set variant</button>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => onVariant('')}>Clear</button>
          </form>
          <button type="button" className="btn btn-sm mt-1.5" disabled={busy} onClick={onProps} title="Preset, difficulty, topics and time belong to the question, so they also change it in the bank and other papers">Question properties…</button>
        </>
      )}
      {notices.map((n) => (
        <p key={n} className="mt-1 flex items-start justify-between gap-2 text-xs text-ink" role="status">
          <span>{n}</span>
          {!results && <button type="button" className="btn btn-sm btn-quiet shrink-0" onClick={onDismiss}>Dismiss</button>}
        </p>
      ))}
      {results && (
        <div className="mt-1.5 text-xs" role="status">
          <div className="flex items-center justify-between gap-2">
            <span className={failed.length ? 'font-semibold text-danger' : 'font-semibold text-success'}>
              {failed.length ? `${failed.length} of ${results.length} failed` : `${results.length} updated`}
            </span>
            <button type="button" className="btn btn-sm btn-quiet" onClick={onDismiss}>Dismiss</button>
          </div>
          {failed.length > 0 && (
            <ul className="mt-1 grid gap-0.5">
              {failed.map((r) => <li key={r.id} className="text-danger"><span className="font-medium">{r.label}:</span> {r.message ?? 'failed'}</li>)}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

type PropAction = 'set_preset' | 'set_difficulty' | 'add_topics' | 'remove_topics' | 'set_estimated_time';
const ACTION_LABEL: Record<PropAction, string> = {
  set_preset: 'Set grading preset',
  set_difficulty: 'Set difficulty',
  add_topics: 'Add topics',
  remove_topics: 'Remove topics',
  set_estimated_time: 'Set estimated time',
};

export function QuestionPropsDialog({
  open, questionIds, labelOf, onClose, onApplied,
}: {
  open: boolean; questionIds: string[]; labelOf: (questionId: string) => string; onClose: () => void; onApplied: () => void;
}) {
  const { catalogue } = useCatalogue();
  const [action, setAction] = useState<PropAction>('set_preset');
  const [preset, setPreset] = useState('');
  const [difficulty, setDifficulty] = useState('medium');
  const [topics, setTopics] = useState('');
  const [seconds, setSeconds] = useState('');
  const [allOrNothing, setAllOrNothing] = useState(false);
  const [known, setKnown] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<BulkResult | null>(null);

  useEffect(() => {
    if (!open) return;
    setError(null); setResult(null); setBusy(false);
    questionApi.topics().then(setKnown, () => undefined);
  }, [open]);

  const value = (): unknown => {
    switch (action) {
      case 'set_preset': return preset;
      case 'set_difficulty': return difficulty;
      case 'add_topics':
      case 'remove_topics': return topics.split(',').map((t) => t.trim()).filter(Boolean);
      case 'set_estimated_time': return seconds.trim() === '' ? null : Math.round(Number(seconds));
    }
  };
  const invalid =
    (action === 'set_preset' && !preset) ||
    ((action === 'add_topics' || action === 'remove_topics') && (value() as string[]).length === 0) ||
    (action === 'set_estimated_time' && seconds.trim() !== '' && !(Number(seconds) >= 0 && Number(seconds) <= 36000));

  const submit = async () => {
    setBusy(true); setError(null);
    try {
      const r = await bankApi.bulk(questionIds, action as BulkAction, value(), allOrNothing);
      setResult(r);
      if (r.succeeded > 0) onApplied();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const presets = (catalogue?.presets ?? []).filter((p) => !p.archived && p.latest_version != null);
  const failures = result?.results.filter((r) => !r.ok) ?? [];

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={`Question properties (${questionIds.length})`}
      width={560}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>{result ? 'Close' : 'Cancel'}</button>
          {!result && <button type="button" className="btn btn-primary" disabled={busy || invalid} onClick={() => void submit()}>{busy ? 'Applying…' : 'Apply'}</button>}
        </>
      }
    >
      <div className="grid gap-3">
        <p className="text-sm text-soft">These fields belong to the question, not to this paper: the change is visible in the bank and every other examination that uses the question.</p>
        <SelectField label="Change" value={action} onChange={(e) => { setAction(e.target.value as PropAction); setResult(null); }}>
          {(Object.keys(ACTION_LABEL) as PropAction[]).map((a) => <option key={a} value={a}>{ACTION_LABEL[a]}</option>)}
        </SelectField>
        {action === 'set_preset' && (
          <SelectField label="Grading preset" hint="Latest version. Questions whose type the preset cannot grade are reported and skipped." value={preset} onChange={(e) => setPreset(e.target.value)}>
            <option value="">Choose a preset…</option>
            {presets.map((p) => <option key={p.key} value={`${p.key}@${p.latest_version}`}>{p.name}</option>)}
          </SelectField>
        )}
        {action === 'set_difficulty' && (
          <SelectField label="Difficulty" value={difficulty} onChange={(e) => setDifficulty(e.target.value)}>
            {DIFFICULTIES.map((d) => <option key={d.value} value={d.value}>{d.label}</option>)}
          </SelectField>
        )}
        {(action === 'add_topics' || action === 'remove_topics') && (
          <>
            <TextField label="Topics" list="bulk-topics" hint="Separate several topics with commas." value={topics} onChange={(e) => setTopics(e.target.value)} />
            <datalist id="bulk-topics">{known.map((t) => <option key={t} value={t} />)}</datalist>
          </>
        )}
        {action === 'set_estimated_time' && (
          <TextField label="Estimated time per question (seconds)" type="number" min={0} max={36000} className="w-48" hint="Leave empty to clear the estimate." value={seconds} onChange={(e) => setSeconds(e.target.value)} />
        )}
        <Checkbox label="All or nothing" hint="Off: questions that cannot take the change are skipped and listed; the rest are updated." checked={allOrNothing} onChange={setAllOrNothing} />
        {error && <ErrorNotice message={error} />}
        {result && (
          <div role="status" className={`notice ${failures.length ? 'notice-warning' : 'notice-success'}`}>
            <p className="font-medium">
              {result.applied ? `${result.succeeded} updated${failures.length ? `, ${failures.length} skipped` : ''}.` : `Nothing changed: ${failures.length} failed and “all or nothing” was on.`}
            </p>
            {failures.length > 0 && (
              <ul className="mt-1 grid gap-0.5 text-xs">
                {failures.map((f) => <li key={f.id}><span className="font-medium">{labelOf(f.id)}:</span> {f.message ?? f.code ?? 'failed'}</li>)}
              </ul>
            )}
          </div>
        )}
      </div>
    </Dialog>
  );
}
