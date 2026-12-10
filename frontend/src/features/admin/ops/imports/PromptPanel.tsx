import { useState } from 'react';
import { ErrorNotice } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { CopyButton } from '../shared/bits';
import { PROMPT_MODES, fetchPrompt, type PromptMode } from './importsV2';

/** Builds the prompt for an external AI tool from the current preset library and schemas. */
export function PromptPanel() {
  const [mode, setMode] = useState<PromptMode>('complete_paper');
  const [sections, setSections] = useState('');
  const [verify, setVerify] = useState(false);
  const [diagrams, setDiagrams] = useState(true);
  const [report, setReport] = useState(true);
  const [title, setTitle] = useState('');
  const [notes, setNotes] = useState('');
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const needSections = mode === 'selected_sections' && !sections.trim();
  const current = PROMPT_MODES.find((m) => m.value === mode)!;

  const generate = async () => {
    setBusy(true);
    setError(null);
    try {
      setText(await fetchPrompt({ mode, sections, verify, preserveDiagrams: diagrams, reportIssues: report, title, notes }));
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
      <fieldset className="mt-3 grid gap-2">
        <legend className="field-label mb-1">What should the tool do?</legend>
        {PROMPT_MODES.map((m) => (
          <label key={m.value} className="flex items-start gap-2 text-sm">
            <input type="radio" name="prompt-mode" className="mt-[3px]" checked={mode === m.value} onChange={() => setMode(m.value)} />
            <span><strong>{m.label}</strong><span className="block text-xs text-mute">{m.hint}</span></span>
          </label>
        ))}
      </fieldset>
      {mode === 'selected_sections' && (
        <div className="field mt-3">
          <label className="field-label" htmlFor="prompt-sections">Sections to convert</label>
          <textarea id="prompt-sections" className="textarea" rows={2} maxLength={4000} value={sections} onChange={(e) => setSections(e.target.value)} placeholder="e.g. Physics Section A; Chemistry questions 1 to 20" aria-describedby="prompt-sections-hint" />
          <span id="prompt-sections-hint" className="field-hint">Name them as they appear in your source. Everything else is ignored.</span>
        </div>
      )}
      <div className="ops-grid-2 mt-3">
        <div className="field">
          <label className="field-label" htmlFor="prompt-title-in">Examination title (optional)</label>
          <input id="prompt-title-in" className="input" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
        </div>
      </div>
      <fieldset className="mt-3 grid gap-2">
        <legend className="sr-only">Options</legend>
        <label className="ops-inline-check"><input type="checkbox" checked={verify} onChange={(e) => setVerify(e.target.checked)} /> Ask the tool to verify each supplied solution (it reports disagreements, it never changes your key)</label>
        <label className="ops-inline-check"><input type="checkbox" checked={diagrams} onChange={(e) => setDiagrams(e.target.checked)} /> Keep every diagram as a separate image file referenced from the question</label>
        <label className="ops-inline-check"><input type="checkbox" checked={report} onChange={(e) => setReport(e.target.checked)} /> Ask the tool to report ambiguities and missing images or answers</label>
      </fieldset>
      <p className="ops-hint mt-1">The tool is always told never to invent content. In &ldquo;{current.label}&rdquo; mode it must not mark anything as verified.</p>
      <div className="field mt-3">
        <label className="field-label" htmlFor="prompt-notes">Notes for the tool (optional)</label>
        <textarea id="prompt-notes" className="textarea" rows={3} maxLength={4000} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Subject, level, number of questions, marking scheme…" />
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button type="button" className="btn btn-primary" disabled={busy || needSections} onClick={() => void generate()}>{busy ? 'Generating…' : 'Generate prompt'}</button>
        {text && <CopyButton text={text} label="Copy prompt" />}
        {needSections && <span className="text-xs text-mute">Name the sections first.</span>}
      </div>
      {error && <div className="mt-2"><ErrorNotice message={error} /></div>}
      {text && (
        <textarea className="textarea mono ops-prompt" readOnly rows={14} aria-label="Generated prompt" value={text} onFocus={(e) => e.currentTarget.select()} />
      )}
      <div className="notice notice-warning mt-3">
        AI-generated questions, answer keys and solutions can be wrong. Everything imported from such a file arrives <strong>unverified</strong> and
        must be checked by an administrator before the examination is published.
      </div>
    </section>
  );
}
