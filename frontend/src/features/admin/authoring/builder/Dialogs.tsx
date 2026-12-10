/** Builder dialogs: add question, add from bank, section settings, confirmation. */
import { useEffect, useState } from 'react';
import { Dialog } from '@/components/Dialog';
import { Checkbox, ErrorNotice, SelectField, TextField } from '@/components/ui';
import { ApiError, errorMessage } from '@/lib/api';
import { QUESTION_TYPE_LABELS, type QuestionType } from '@/lib/types';
import { questionApi } from '../client';
import { TYPE_HINTS } from '../defaults';
import { MarkdownField } from '../editor/MarkdownField';
import type { QuestionBrief, TreeNode } from '../types';
import { NodePolicyFields } from './NodePolicyFields';
import { checkNodeForm, settingsErrors, toNodeForm, toSettings, type FieldKey, type NodeForm } from './policies';

export const QUESTION_TYPES = Object.keys(QUESTION_TYPE_LABELS) as QuestionType[];

export function ConfirmDialog({
  open, title, children, confirmLabel, danger, busy, onConfirm, onClose,
}: {
  open: boolean; title: string; children: React.ReactNode; confirmLabel: string; danger?: boolean; busy?: boolean;
  onConfirm: () => void; onClose: () => void;
}) {
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={title}
      width={460}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose} disabled={busy}>Cancel</button>
          <button type="button" className={`btn ${danger ? 'btn-danger' : 'btn-primary'}`} onClick={onConfirm} disabled={busy}>{busy ? 'Working…' : confirmLabel}</button>
        </>
      }
    >
      <div className="text-sm">{children}</div>
    </Dialog>
  );
}

export function AddQuestionDialog({
  open, onClose, onCreate, targetLabel,
}: { open: boolean; onClose: () => void; onCreate: (type: QuestionType) => Promise<void>; targetLabel: string }) {
  const [type, setType] = useState<QuestionType>('mcq');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { if (open) { setError(null); setBusy(false); } }, [open]);
  const submit = async () => {
    setBusy(true);
    try {
      await onCreate(type);
      onClose();
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  };
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Add a new question"
      width={520}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={submit}>{busy ? 'Creating…' : 'Create question'}</button>
        </>
      }
    >
      <p className="mb-3 text-sm text-soft">It will be added to <strong>{targetLabel}</strong>. A suggested grading preset is applied; you can change it afterwards.</p>
      <fieldset>
        <legend className="field-label mb-1">Question type</legend>
        <div className="grid gap-1">
          {QUESTION_TYPES.map((t) => (
            <label key={t} className={`flex cursor-pointer items-start gap-2 rounded border px-3 py-2 ${type === t ? 'border-forest bg-forest-tint' : 'border-line bg-white'}`}>
              <input type="radio" name="qtype" className="mt-[3px]" checked={type === t} onChange={() => setType(t)} />
              <span>
                <span className="block text-sm font-medium">{QUESTION_TYPE_LABELS[t]}</span>
                <span className="block text-xs text-soft">{TYPE_HINTS[t]}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      {error && <div className="mt-3"><ErrorNotice message={error} /></div>}
    </Dialog>
  );
}

export function BankPickerDialog({
  open, onClose, examId, targetLabel, onAdd,
}: { open: boolean; onClose: () => void; examId: string; targetLabel: string; onAdd: (ids: string[]) => Promise<void> }) {
  const [q, setQ] = useState('');
  const [type, setType] = useState('');
  const [rows, setRows] = useState<QuestionBrief[]>([]);
  const [count, setCount] = useState(0);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setPicked(new Set());
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const c = new AbortController();
    const t = window.setTimeout(() => {
      questionApi.list({ q, type, exclude_exam: examId, limit: 30 }, c.signal).then(
        (r) => { setRows(r.results); setCount(r.count); setError(null); },
        (e) => { if ((e as Error).name !== 'AbortError') setError(errorMessage(e)); },
      );
    }, 250);
    return () => { window.clearTimeout(t); c.abort(); };
  }, [open, q, type, examId]);

  const loadMore = async () => {
    const r = await questionApi.list({ q, type, exclude_exam: examId, limit: 30, offset: rows.length });
    setRows((x) => [...x, ...r.results]);
  };
  const submit = async () => {
    setBusy(true);
    try {
      await onAdd([...picked]);
      onClose();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Add from question bank"
      width={720}
      footer={
        <>
          <span className="mr-auto self-center text-sm text-soft">{picked.size} selected</span>
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="button" className="btn btn-primary" disabled={!picked.size || busy} onClick={submit}>{busy ? 'Adding…' : `Add to ${targetLabel}`}</button>
        </>
      }
    >
      <div className="mb-3 grid gap-2 sm:grid-cols-[1fr_200px]">
        <TextField label="Search" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Title, text or external ID" />
        <SelectField label="Type" value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">All types</option>
          {QUESTION_TYPES.map((t) => <option key={t} value={t}>{QUESTION_TYPE_LABELS[t]}</option>)}
        </SelectField>
      </div>
      {error && <ErrorNotice message={error} />}
      {rows.length === 0 && !error ? (
        <p className="py-6 text-center text-sm text-soft">No matching questions outside this paper.</p>
      ) : (
        <ul className="divide-y divide-line rounded border border-line" aria-label="Bank questions">
          {rows.map((r) => (
            <li key={r.id} className="px-3 py-2">
              <Checkbox
                checked={picked.has(r.id)}
                onChange={(on) => setPicked((s) => { const n = new Set(s); on ? n.add(r.id) : n.delete(r.id); return n; })}
                label={<span className="font-medium">{r.title || (r.snippet ?? '').slice(0, 80) || 'Untitled question'}</span>}
                hint={`${QUESTION_TYPE_LABELS[r.type]}${r.preset ? ` · ${r.preset.name}` : ''}${r.topics.length ? ` · ${r.topics.join(', ')}` : ''}${r.error_count ? ` · ${r.error_count} problem${r.error_count === 1 ? '' : 's'}` : ''}`}
              />
            </li>
          ))}
        </ul>
      )}
      {rows.length < count && <div className="mt-2 text-center"><button type="button" className="btn btn-sm" onClick={loadMore}>Show more ({count - rows.length} left)</button></div>}
    </Dialog>
  );
}

export function NodeDialog({
  node, sectional, onClose, onSave, onDelete,
}: {
  node: TreeNode | null; sectional: boolean; onClose: () => void;
  onSave: (id: string, body: Record<string, unknown>) => Promise<void>;
  onDelete: (node: TreeNode) => Promise<void>;
}) {
  const [title, setTitle] = useState('');
  const [instructions, setInstructions] = useState('');
  const [minutes, setMinutes] = useState('');
  const [form, setForm] = useState<NodeForm>(() => toNodeForm({}));
  const [fieldErrors, setFieldErrors] = useState<Partial<Record<FieldKey, string>>>({});
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const nodeId = node?.id;

  useEffect(() => {
    if (!node) return;
    setTitle(node.title);
    setInstructions(node.instructions_md);
    setMinutes(node.duration_seconds ? String(Math.round(node.duration_seconds / 60)) : '');
    setForm(toNodeForm(node.settings));
    setFieldErrors({});
    setConfirmDelete(false);
    setError(null);
    // Re-initialise only when a different node is opened, not on every tree refresh.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nodeId]);

  if (!node) return <Dialog open={false} onClose={onClose} title="Section">{null}</Dialog>;
  const isSection = node.kind === 'section';
  const count = node.items.length + (node.subsections ?? []).reduce((n, c) => n + c.items.length, 0);

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      onClose();
    } catch (e) {
      const fe = e instanceof ApiError ? settingsErrors(e.details) : {};
      setFieldErrors(fe);
      setError(Object.keys(fe).length ? 'The server rejected some policies; see the highlighted rows.' : errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const save = () => {
    const local = checkNodeForm(form);
    setFieldErrors(local);
    if (Object.keys(local).length) {
      setError('Fix the highlighted policy rows first.');
      return Promise.resolve();
    }
    return run(() => {
      const body: Record<string, unknown> = { title: title.trim() || 'Untitled', instructions_md: instructions, settings: toSettings(form) };
      if (isSection && sectional) body.duration_seconds = minutes ? Math.round(Number(minutes) * 60) : null;
      return onSave(node.id, body);
    });
  };

  return (
    <Dialog
      open
      onClose={onClose}
      title={isSection ? 'Section settings' : 'Subsection settings'}
      width={700}
      footer={
        confirmDelete ? (
          <>
            <span className="mr-auto self-center text-sm">
              Delete{count ? ` and remove ${count} question${count === 1 ? '' : 's'} from this paper` : ''}? The questions stay in the bank.
            </span>
            <button type="button" className="btn" onClick={() => setConfirmDelete(false)}>Keep</button>
            <button type="button" className="btn btn-danger" disabled={busy} onClick={() => run(() => onDelete(node))}>Delete {isSection ? 'section' : 'subsection'}</button>
          </>
        ) : (
          <>
            <button type="button" className="btn btn-danger mr-auto" onClick={() => setConfirmDelete(true)}>Delete…</button>
            <button type="button" className="btn" onClick={onClose}>Cancel</button>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void save()}>{busy ? 'Saving…' : 'Save'}</button>
          </>
        )
      }
    >
      <div className="grid gap-3">
        <TextField label="Title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} />
        {isSection && sectional && (
          <TextField
            label="Time limit (minutes)"
            type="number"
            min={1}
            max={1440}
            className="w-48"
            hint="Required: the examination uses sectional timing."
            value={minutes}
            onChange={(e) => setMinutes(e.target.value)}
          />
        )}
        <MarkdownField label="Instructions shown before this part (optional)" rows={3} value={instructions} onChange={setInstructions} />
        <NodePolicyFields
          form={form}
          errors={fieldErrors}
          isSection={isSection}
          parentLabel={isSection ? 'the examination' : 'the section or examination'}
          onChange={(patch) => { setForm((f) => ({ ...f, ...patch })); setFieldErrors({}); }}
        />
        {error && <ErrorNotice message={error} />}
      </div>
    </Dialog>
  );
}
