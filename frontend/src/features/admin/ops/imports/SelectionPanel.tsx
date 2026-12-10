import { useEffect, useRef } from 'react';
import { VerificationBadge } from '../../authoring/bank/VerificationBadge';
import type { ImportJob, TreeNode } from '../types';
import { allQuestions, walkQuestions, type Draft } from './commitModel';
import { describePolicies, treeOf, type ImportedQuestion, type PolicyNode } from './importsV2';

function questionsOf(node: TreeNode): ImportedQuestion[] {
  const own = [...walkQuestions(node.entries)].map((x) => x.q as ImportedQuestion);
  return [...own, ...(node.subsections ?? []).flatMap(questionsOf)];
}

function TriCheckbox({ ids, excluded, onToggle, label }: { ids: string[]; excluded: Draft['excluded']; onToggle: (ids: string[], on: boolean) => void; label: string }) {
  const ref = useRef<HTMLInputElement>(null);
  const on = ids.filter((id) => !excluded[id]).length;
  const all = ids.length > 0 && on === ids.length;
  useEffect(() => { if (ref.current) ref.current.indeterminate = on > 0 && !all; }, [on, all]);
  return <input ref={ref} type="checkbox" className="mt-[3px] shrink-0" aria-label={label} checked={all} disabled={ids.length === 0} onChange={(e) => onToggle(ids, e.target.checked)} />;
}

function QuestionRow({ q, excluded, onToggle }: { q: ImportedQuestion; excluded: Draft['excluded']; onToggle: (ids: string[], on: boolean) => void }) {
  const ai = q.generated_by === 'ai';
  return (
    <li className="flex items-start gap-2 py-1">
      <input type="checkbox" className="mt-[3px] shrink-0" id={`sel-${q.id}`} checked={!excluded[q.id]} onChange={(e) => onToggle([q.id], e.target.checked)} />
      <label htmlFor={`sel-${q.id}`} className="min-w-0 flex-1 text-sm leading-snug">
        <span className="font-medium">{q.title || 'Untitled question'}</span>{' '}
        <span className="text-xs text-mute">{q.id}</span>
        <span className="mt-1 flex flex-wrap items-center gap-1 text-xs">
          <span className="tag">{q.type}</span>
          <VerificationBadge status={q.verification_status ?? 'unverified'} />
          {ai && <span className="tag tag-info" title="The archive says an AI assistant wrote this question's key or solution">AI generated</span>}
          {q.variant_key && <span className="tag" title="Alternative of other questions with the same variant key">Variant: {q.variant_key}</span>}
          {q.pin_position && <span className="tag">Pinned</span>}
          {q.duplicate && <span className="tag tag-warning">Already in the bank</span>}
          {!q.has_solution && <span className="tag">No solution</span>}
        </span>
        {q.verification_note && <span className="mt-1 block text-xs text-soft">{q.verification_note}</span>}
      </label>
    </li>
  );
}

function NodeBlock({ node, depth, draft, onToggle }: { node: PolicyNode; depth: number; draft: Draft; onToggle: (ids: string[], on: boolean) => void }) {
  const ids = questionsOf(node).map((q) => q.id);
  const policies = describePolicies(node.policies);
  return (
    <li className={depth ? 'ml-3 border-l border-line pl-3 sm:ml-5' : ''}>
      <div className="flex items-start gap-2 py-1">
        <TriCheckbox ids={ids} excluded={draft.excluded} onToggle={onToggle} label={`Import everything in ${node.title}`} />
        <div className="min-w-0">
          <p className="text-sm font-medium">{node.title} <span className="text-xs font-normal text-mute">{ids.length} {ids.length === 1 ? 'question' : 'questions'}</span></p>
          {policies.length > 0 && <p className="flex flex-wrap gap-1 text-xs">{policies.map((p) => <span key={p} className="tag tag-forest">{p}</span>)}</p>}
        </div>
      </div>
      <ul className="m-0 list-none p-0 pl-6">
        {node.entries.map((e) => e.kind === 'question' ? (
          <QuestionRow key={e.id} q={e as ImportedQuestion} excluded={draft.excluded} onToggle={onToggle} />
        ) : (
          <li key={e.id} className="py-1">
            <div className="flex items-start gap-2">
              <TriCheckbox ids={e.questions.map((q) => q.id)} excluded={draft.excluded} onToggle={onToggle} label={`Import the passage ${e.title || e.id} with its questions`} />
              <p className="text-sm font-medium">Passage: {e.title || e.id} <span className="text-xs font-normal text-mute">{e.questions.length} questions</span></p>
            </div>
            <ul className="m-0 list-none p-0 pl-6">
              {e.questions.map((q) => <QuestionRow key={q.id} q={q as ImportedQuestion} excluded={draft.excluded} onToggle={onToggle} />)}
            </ul>
          </li>
        ))}
        {(node.subsections ?? []).map((s) => <NodeBlock key={s.id} node={s as PolicyNode} depth={depth + 1} draft={draft} onToggle={onToggle} />)}
      </ul>
    </li>
  );
}

/** Selective import: tick the sections and questions to bring in; everything is ticked by default. */
export function SelectionPanel({ job, draft, onChange, onTrust }: { job: ImportJob; draft: Draft; onChange: (excluded: Draft['excluded']) => void; onTrust: (trust: boolean) => void }) {
  const questions = allQuestions(job) as ImportedQuestion[];
  const chosen = questions.filter((q) => !draft.excluded[q.id]);
  const count = (pred: (q: ImportedQuestion) => boolean) => chosen.filter(pred).length;
  const toggle = (ids: string[], on: boolean) => {
    const next = { ...draft.excluded };
    for (const id of ids) { if (on) delete next[id]; else next[id] = true; }
    onChange(next);
  };
  const verified = count((q) => q.verification_status === 'verified');
  const ai = count((q) => q.generated_by === 'ai');
  const review = count((q) => q.verification_status === 'needs_review');
  return (
    <section className="ops-block" aria-labelledby="sel-title">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="sel-title" className="text-lg">What to import</h2>
        <span className="flex gap-2">
          <button type="button" className="btn btn-sm" onClick={() => onChange({})}>Select all</button>
          <button type="button" className="btn btn-sm" onClick={() => toggle(questions.map((q) => q.id), false)}>Select none</button>
        </span>
      </div>
      <p className="ops-hint mt-1" role="status">
        {chosen.length} of {questions.length} questions selected
        {verified > 0 && <> · {verified} marked verified in the archive</>}
        {review > 0 && <> · {review} flagged for review</>}
        {ai > 0 && <> · {ai} AI generated</>}
      </p>
      <p className="ops-hint">Imported questions always arrive <strong>unverified</strong> (or &ldquo;needs review&rdquo; when the archive says so) and are never published. Unticked questions are left out entirely.</p>
      <ul className="m-0 mt-2 list-none p-0" aria-label="Sections and questions in the archive">
        {treeOf(job).map((s) => <NodeBlock key={s.id} node={s} depth={0} draft={draft} onToggle={toggle} />)}
      </ul>
      {verified > 0 && (
        <label className="mt-3 flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-[3px]" checked={draft.trustVerification} onChange={(e) => onTrust(e.target.checked)} />
          <span>Trust the &ldquo;verified&rdquo; marks in this archive
            <span className="block text-xs text-mute">Only for archives from a source you control. AI generated questions are never imported as verified. You are recorded as the verifier.</span>
          </span>
        </label>
      )}
    </section>
  );
}
