import { useMemo, useState } from 'react';
import { Link } from 'react-router';
import { ErrorNotice, Loading } from '@/components/ui';
import { ApiError, errorMessage } from '@/lib/api';
import { pluralize } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { examApi } from '../client';
import type { ImportJob } from '../types';
import { buildPayload, emptyDraft, neededPresets, summarise, unresolved, type Draft } from './commitModel';
import { DuplicatesPanel, PresetConflictsPanel } from './ConflictPanels';
import { commitJob, type CommitResultV2 } from './importsV2';
import { MergeWorkspace } from './MergeWorkspace';
import { SelectionPanel } from './SelectionPanel';

/** Decisions, final summary and the Commit button for a valid job. */
export function CommitWorkspace({ job }: { job: ImportJob }) {
  const [draft, setDraft] = useState<Draft>(() => emptyDraft(job.tree?.exam?.title ?? ''));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<CommitResultV2 | null>(null);

  const merge = draft.mode === 'merge';
  const drafts = useResource(() => examApi.drafts(), [], { enabled: merge });
  const target = useResource(() => examApi.tree(draft.targetId), [draft.targetId], { enabled: merge && Boolean(draft.targetId) });

  const open = unresolved(draft, job);
  const summary = useMemo(() => summarise(draft, job), [draft, job]);
  const set = (patch: Partial<Draft>) => setDraft((d) => ({ ...d, ...patch }));
  const targetTitle = drafts.data?.find((d) => d.id === draft.targetId)?.title ?? 'the selected draft';
  const conflicts = job.conflicts ?? { duplicates: [], presets: [] };

  const commit = async () => {
    setBusy(true);
    setError(null);
    try {
      setResult(await commitJob(job.id, buildPayload(draft, job)));
      // The page is deliberately not reloaded: the job is now 'committed' and this result panel must stay.
    } catch (err) {
      if (err instanceof ApiError && err.code === 'unresolved_conflicts') {
        setError('The server found decisions that are still open (the data may have changed since the upload). Reload the page and try again.');
      } else if (err instanceof ApiError && Array.isArray((err.details as { errors?: unknown[] } | undefined)?.errors)) {
        const list = (err.details as { errors: { message?: string; question_id?: string }[] }).errors;
        setError(`${err.message} ${list.slice(0, 5).map((e) => `${e.question_id ? `[${e.question_id}] ` : ''}${e.message ?? ''}`).join(' ')}`);
      } else setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  if (result) {
    return (
      <section className="ops-block" aria-labelledby="done-title">
        <div className="notice notice-success" role="status">
          <h2 id="done-title" className="text-lg">{result.created_exam ? 'Draft examination created' : 'Questions merged into the draft'}</h2>
          <p className="mt-1">The examination is a <strong>draft</strong>. Nothing has been published or made visible to students.</p>
          <ul className="ops-counts mt-2">
            {Object.entries(result.counts).filter(([, n]) => n > 0).map(([k, n]) => <li key={k}>{k.replace(/_/g, ' ')}: <strong>{n}</strong></li>)}
          </ul>
          {result.selection && result.selection.mode !== 'all' && <p className="mt-2 text-sm">Selective import: {pluralize(result.selection.questions, 'question')} chosen from the archive. Imported questions are <strong>unverified</strong>; check them in the question bank.</p>}
          {result.paper.warning_count > 0 || result.paper.error_count > 0 ? (
            <p className="mt-2 text-sm">The paper currently has {pluralize(result.paper.error_count, 'error')} and {pluralize(result.paper.warning_count, 'warning')}; review them in the builder.</p>
          ) : null}
          <p className="mt-3"><Link className="btn btn-primary" to={`/admin/exams/${result.exam_id}/build`}>Open in the builder</Link></p>
        </div>
      </section>
    );
  }

  return (
    <div className="ops-stack">
      <section className="ops-block" aria-labelledby="dest-title">
        <h2 id="dest-title" className="text-lg">Destination</h2>
        <fieldset className="ops-radios mt-2">
          <legend className="sr-only">Where should the content go?</legend>
          <label><input type="radio" name="mode" checked={!merge} onChange={() => set({ mode: 'new_exam' })} /> Create a new draft examination</label>
          <label><input type="radio" name="mode" checked={merge} onChange={() => set({ mode: 'merge' })} /> Merge into an existing draft examination</label>
        </fieldset>
        {!merge ? (
          <div className="field mt-3 ops-narrow-field">
            <label className="field-label" htmlFor="new-title">Title of the new draft</label>
            <input id="new-title" className="input" maxLength={200} value={draft.title} onChange={(e) => set({ title: e.target.value })} />
            <span className="field-hint">Leave empty to use the title from the archive. Timing, policies and instructions are taken from the archive.</span>
          </div>
        ) : (
          <div className="field mt-3 ops-narrow-field">
            <label className="field-label" htmlFor="target">Draft to merge into</label>
            {drafts.loading && !drafts.data ? <Loading /> : (
              <select id="target" className="select" value={draft.targetId} onChange={(e) => set({ targetId: e.target.value, nodes: {}, placements: {} })}>
                <option value="">Choose a draft…</option>
                {(drafts.data ?? []).map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
              </select>
            )}
            {drafts.data && drafts.data.length === 0 && <span className="field-hint">There are no draft examinations. Create a new draft instead.</span>}
            <span className="field-hint">Only questions are added; the draft&apos;s timing, policies and existing content stay as they are.</span>
          </div>
        )}
      </section>

      <SelectionPanel job={job} draft={draft} onChange={(excluded) => set({ excluded })} onTrust={(trustVerification) => set({ trustVerification })} />

      {merge && draft.targetId && (
        <section className="ops-block" aria-labelledby="ws-title">
          <h2 id="ws-title" className="text-lg">Merge workspace</h2>
          {target.loading && !target.data ? <Loading /> : target.error ? <ErrorNotice message={target.error} /> : target.data && job.tree ? (
            <MergeWorkspace
              tree={job.tree.sections}
              target={target.data.sections}
              draft={draft}
              onNode={(id, c) => setDraft((d) => { const nodes = { ...d.nodes }; if (c) nodes[id] = c; else delete nodes[id]; return { ...d, nodes }; })}
              onPlacement={(id, p) => setDraft((d) => { const placements = { ...d.placements }; if (p) placements[id] = p; else delete placements[id]; return { ...d, placements }; })}
            />
          ) : null}
        </section>
      )}

      <DuplicatesPanel duplicates={conflicts.duplicates.filter((d) => !draft.excluded[d.question_id])} draft={draft} onChange={(id, c) => setDraft((d) => ({ ...d, duplicates: { ...d.duplicates, [id]: c } }))} />
      <PresetConflictsPanel presets={neededPresets(draft, job)} draft={draft} onChange={(ref, c) => setDraft((d) => ({ ...d, presets: { ...d.presets, [ref]: c } }))} />

      <section className="ops-block" aria-labelledby="sum-title">
        <h2 id="sum-title" className="text-lg">Summary</h2>
        <p className="mt-1 text-sm">
          {merge ? <>Merge into <strong>{targetTitle}</strong> (stays a draft): </> : <>Create a new <strong>draft</strong> examination: </>}
          {pluralize(summary.added, 'question')} will be added
          {summary.copies > 0 && <> ({summary.copies} as copies)</>}
          {summary.reused > 0 && <>, {pluralize(summary.reused, 'existing question')} reused</>}
          {summary.skipped > 0 && <>, {summary.skipped} skipped</>}
          {merge && (summary.newSections > 0 || summary.newSubsections > 0) && <>; {pluralize(summary.newSections, 'section')} and {pluralize(summary.newSubsections, 'subsection')} will be created</>}
          {summary.presetsCreated > 0 && <>; {pluralize(summary.presetsCreated, 'grading preset')} will be added to the library</>}.
        </p>
        <p className="ops-hint">This is a preview from your decisions; the server checks everything again. An import never publishes anything and never changes existing questions or presets.</p>
        {open.length > 0 && (
          <div className="notice notice-warning mt-3">
            <strong>Commit is disabled until {open.length === 1 ? 'this is' : 'these are'} resolved:</strong>
            <ul className="ops-blockers">{open.map((m) => <li key={m}>{m}</li>)}</ul>
          </div>
        )}
        {error && <div className="mt-3"><ErrorNotice message={error} /></div>}
        <div className="mt-3">
          <button type="button" className="btn btn-primary" disabled={open.length > 0 || busy} onClick={() => void commit()}>
            {busy ? 'Committing…' : merge ? 'Commit: merge into draft' : 'Commit: create draft examination'}
          </button>
        </div>
      </section>
    </div>
  );
}
