/** Save an examination's structure, node policies, exam policies and timing as a reusable template (no questions, no dates). */
import { useEffect, useState } from 'react';
import { Dialog } from '@/components/Dialog';
import { ErrorNotice, TextAreaField, TextField } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { examApi } from '../client';

export function SaveTemplateDialog({ open, examId, defaultName, onClose, onSaved }: { open: boolean; examId: string; defaultName: string; onClose: () => void; onSaved: (name: string) => void }) {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { if (open) { setName(defaultName); setDescription(''); setError(null); setBusy(false); } }, [open, defaultName]);
  const submit = async () => {
    if (!name.trim()) return setError('Give the template a name.');
    setBusy(true);
    setError(null);
    try {
      await examApi.saveAsTemplate(examId, name.trim(), description.trim());
      onSaved(name.trim());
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
      title="Save as template"
      width={520}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void submit()}>{busy ? 'Saving…' : 'Save template'}</button>
        </>
      }
    >
      <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <p className="text-sm text-soft">
          Keeps the sections and subsections, their policies, the examination policies and timing defaults. Questions, dates and student data are not copied
          (section choice is kept by section position). Only saved settings are included.
        </p>
        <TextField label="Template name" maxLength={120} value={name} autoFocus onChange={(e) => setName(e.target.value)} />
        <TextAreaField label="Description (optional)" rows={2} maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />
        {error && <ErrorNotice message={error} />}
        <button type="submit" className="sr-only" tabIndex={-1}>Save</button>
      </form>
    </Dialog>
  );
}
