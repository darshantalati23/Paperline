import { useState } from 'react';
import { ErrorNotice } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { importApi } from '../client';
import { CopyButton } from '../shared/bits';

/** Builds the prompt for an external AI tool from the current preset library and schemas. */
export function PromptPanel() {
  const [verify, setVerify] = useState(false);
  const [title, setTitle] = useState('');
  const [notes, setNotes] = useState('');
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const generate = async () => {
    setBusy(true);
    setError(null);
    try {
      setText(await importApi.prompt({ verify, title, notes }));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="prompt-title" className="ops-block">
      <h2 id="prompt-title" className="text-lg">Prompt for an AI tool</h2>
      <p className="ops-hint">
        Generates a prompt that asks an external assistant to write an archive in this format. Paperline does not call any AI
        service; copy the prompt into the tool of your choice, then upload the resulting ZIP.
      </p>
      <div className="ops-grid-2 mt-3">
        <div className="field">
          <label className="field-label" htmlFor="prompt-title-in">Examination title (optional)</label>
          <input id="prompt-title-in" className="input" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div className="field ops-check-field">
          <label className="ops-inline-check">
            <input type="checkbox" checked={verify} onChange={(e) => setVerify(e.target.checked)} />
            Ask the tool to verify each solution before writing it
          </label>
        </div>
      </div>
      <div className="field mt-3">
        <label className="field-label" htmlFor="prompt-notes">Notes for the tool (optional)</label>
        <textarea id="prompt-notes" className="textarea" rows={3} maxLength={4000} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Subject, level, number of questions, marking scheme…" />
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void generate()}>{busy ? 'Generating…' : 'Generate prompt'}</button>
        {text && <CopyButton text={text} label="Copy prompt" />}
      </div>
      {error && <div className="mt-2"><ErrorNotice message={error} /></div>}
      {text && (
        <textarea className="textarea mono ops-prompt" readOnly rows={14} aria-label="Generated prompt" value={text} onFocus={(e) => e.currentTarget.select()} />
      )}
      <div className="notice notice-warning mt-3">
        AI-generated questions, answer keys and solutions can be wrong. Everything imported from such a file must be checked by an
        administrator before the examination is published.
      </div>
    </section>
  );
}
