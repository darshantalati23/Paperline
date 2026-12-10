/** "New examination": title + template choice (templates are editable starting points). */
import { useEffect, useState } from 'react';
import { Dialog } from '@/components/Dialog';
import { ErrorNotice, Loading, TextField } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { examApi } from '../client';
import { TIMING_LABELS } from '../timing';
import type { Exam, ExamTemplate, UserTemplate } from '../types';

export function NewExamDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (exam: Exam) => void }) {
  const [templates, setTemplates] = useState<ExamTemplate[] | null>(null);
  const [saved, setSaved] = useState<UserTemplate[]>([]);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [title, setTitle] = useState('');
  const [template, setTemplate] = useState('custom');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setError(null);
    setBusy(false);
    setDeleting(null);
    examApi.templates().then(setTemplates, (e) => setError(errorMessage(e)));
    examApi.userTemplates().then(setSaved, () => setSaved([]));
  }, [open]);

  const removeTemplate = async (t: UserTemplate) => {
    try {
      await examApi.deleteTemplate(t.id);
      setSaved((x) => x.filter((y) => y.id !== t.id));
      if (template === t.id) setTemplate('custom');
      setDeleting(null);
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const submit = async () => {
    if (!title.trim()) {
      setError('Give the examination a title.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      onCreated(await examApi.create(title.trim(), template));
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="New examination"
      width={600}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={submit}>{busy ? 'Creating…' : 'Create examination'}</button>
        </>
      }
    >
      <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <TextField label="Title" value={title} maxLength={200} autoFocus onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Mock Test 3 – Full syllabus" />
        <fieldset>
          <legend className="field-label mb-1">Start from a template</legend>
          <p className="mb-2 text-xs text-mute">Templates only set up structure and defaults. Everything can be changed afterwards.</p>
          {!templates && !error ? <Loading /> : (
            <div className="grid gap-1.5">
              <p className="text-xs font-semibold uppercase tracking-wide text-mute">Built-in</p>
              {templates?.map((t) => (
                <label key={t.key} className={`flex cursor-pointer items-start gap-2 rounded border px-3 py-2 ${template === t.key ? 'border-forest bg-forest-tint' : 'border-line bg-white'}`}>
                  <input type="radio" name="template" className="mt-[3px]" checked={template === t.key} onChange={() => setTemplate(t.key)} />
                  <span className="min-w-0">
                    <span className="block text-sm font-medium">{t.label}</span>
                    <span className="block text-xs text-soft">{t.description}</span>
                    <span className="block text-xs text-mute">Sections: {t.section_titles.join(' · ')}</span>
                  </span>
                </label>
              ))}
              <p className="mt-2 text-xs font-semibold uppercase tracking-wide text-mute">Your saved templates</p>
              {saved.length === 0 && <p className="text-xs text-mute">None yet. Use “Save as template” in an examination’s settings to keep its structure and policies.</p>}
              {saved.map((t) => (
                <div key={t.id} className={`flex items-start gap-2 rounded border px-3 py-2 ${template === t.id ? 'border-forest bg-forest-tint' : 'border-line bg-white'}`}>
                  <label className="flex min-w-0 flex-1 cursor-pointer items-start gap-2">
                    <input type="radio" name="template" className="mt-[3px]" checked={template === t.id} onChange={() => setTemplate(t.id)} />
                    <span className="min-w-0">
                      <span className="block break-words text-sm font-medium">{t.name}</span>
                      {t.description && <span className="block text-xs text-soft">{t.description}</span>}
                      <span className="block text-xs text-mute">{t.timing_mode ? `${TIMING_LABELS[t.timing_mode]} · ` : ''}Sections: {t.section_titles.join(' · ') || 'none'}</span>
                    </span>
                  </label>
                  {deleting === t.id ? (
                    <span className="flex shrink-0 items-center gap-1">
                      <button type="button" className="btn btn-sm btn-danger" onClick={() => void removeTemplate(t)}>Delete</button>
                      <button type="button" className="btn btn-sm" onClick={() => setDeleting(null)}>Keep</button>
                    </span>
                  ) : (
                    <button type="button" className="btn btn-sm btn-quiet shrink-0" aria-label={`Delete template ${t.name}`} onClick={() => setDeleting(t.id)}>Delete</button>
                  )}
                </div>
              ))}
            </div>
          )}
        </fieldset>
        {error && <ErrorNotice message={error} />}
        <button type="submit" className="sr-only" tabIndex={-1}>Create</button>
      </form>
    </Dialog>
  );
}
