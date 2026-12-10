import { useEffect, useState } from 'react';
import { Dialog } from '@/components/Dialog';
import { TextAreaField } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { VERIFICATION_LABELS, bankApi, type Verification } from './bankApi';

const HELP: Record<Verification, string> = {
  verified: 'Someone has solved the question and checked the answer key and solution. Editing the text, key or solution later sets it back to "Needs review".',
  needs_review: 'The question may be wrong or was changed after it was verified.',
  unverified: 'Nobody has checked the answer key and solution yet (the default for imported questions).',
};

/** Set the academic verification state of one question, with an optional note. */
export function VerifyDialog({
  question, onClose, onDone,
}: {
  question: { id: string; title: string; status: Verification; note: string } | null;
  onClose: () => void;
  onDone: () => void;
}) {
  const [status, setStatus] = useState<Verification>('verified');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (question) {
      setStatus(question.status === 'verified' ? 'needs_review' : 'verified');
      setNote(question.note);
      setError(null);
    }
  }, [question]);

  const save = async () => {
    if (!question) return;
    setBusy(true);
    setError(null);
    try {
      await bankApi.verify(question.id, status, note);
      onDone();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open={question != null}
      onClose={onClose}
      title="Verification status"
      dismissible={!busy}
      footer={<>
        <button type="button" className="btn" disabled={busy} onClick={onClose}>Cancel</button>
        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void save()}>{busy ? 'Saving…' : 'Save status'}</button>
      </>}
    >
      <p className="mb-3 text-sm text-soft">&ldquo;{question?.title || 'Untitled question'}&rdquo;</p>
      <fieldset className="grid gap-2">
        <legend className="field-label mb-1">Status</legend>
        {(['verified', 'needs_review', 'unverified'] as Verification[]).map((s) => (
          <label key={s} className="flex items-start gap-2 text-sm">
            <input type="radio" name="verification-status" className="mt-[3px]" checked={status === s} onChange={() => setStatus(s)} />
            <span><strong>{VERIFICATION_LABELS[s]}</strong><span className="block text-xs text-mute">{HELP[s]}</span></span>
          </label>
        ))}
      </fieldset>
      <TextAreaField className="mt-3" label="Note (optional)" rows={3} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} hint="For example: who checked it, or what looks wrong." />
      {error && <div className="notice notice-danger mt-3" role="alert">{error}</div>}
    </Dialog>
  );
}
