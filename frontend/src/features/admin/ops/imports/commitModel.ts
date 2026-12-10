/**
 * Client-side model of the commit request (docs/api/imports.md "Commit").
 * The page keeps *decisions* in this shape and derives three things from it: the request body,
 * the list of unresolved decisions that keeps Commit disabled, and the summary shown before commit.
 */
import type { Duplicate, Entry, ImportJob, PresetStatus, QuestionEntry, TargetNode, TreeNode } from '../types';

export type NodeChoice = { action: 'create' } | { action: 'existing'; node_id: string } | { action: 'skip' };
export type Placement = { action: 'default' } | { action: 'skip' } | { action: 'existing'; node_id: string; position?: number };
export type DupChoice = 'skip' | 'copy' | 'use_existing';
export type PresetChoice = { kind: 'use_existing' } | { kind: 'import_as'; key: string };

export interface Draft {
  mode: 'new_exam' | 'merge';
  title: string;
  targetId: string;
  nodes: Record<string, NodeChoice>;
  placements: Record<string, Placement>;
  duplicates: Record<string, DupChoice | undefined>;
  presets: Record<string, PresetChoice | undefined>;
}

export const emptyDraft = (title: string): Draft => ({
  mode: 'new_exam', title, targetId: '', nodes: {}, placements: {}, duplicates: {}, presets: {},
});

export const KEY_RE = /^[a-z0-9]+(?:[-_][a-z0-9]+)*$/;

export function presetsNeedingResolution(job: ImportJob): PresetStatus[] {
  return (job.conflicts?.presets ?? []).filter((p) => p.needs_resolution);
}

export function buildPayload(draft: Draft, job: ImportJob): Record<string, unknown> {
  const duplicates: Record<string, string> = {};
  for (const [id, choice] of Object.entries(draft.duplicates)) if (choice) duplicates[id] = choice;
  const preset_resolutions: Record<string, string> = {};
  for (const p of presetsNeedingResolution(job)) {
    const c = draft.presets[p.ref];
    if (c) preset_resolutions[p.ref] = c.kind === 'use_existing' ? 'use_existing' : `import_as:${c.key}`;
  }
  if (draft.mode === 'new_exam') {
    return { mode: 'new_exam', ...(draft.title.trim() ? { title: draft.title.trim() } : {}), preset_resolutions, duplicates };
  }
  const placements: Record<string, unknown> = {};
  for (const [id, p] of Object.entries(draft.placements)) {
    if (p.action === 'default') continue;
    placements[id] = p.action === 'existing' ? { action: 'existing', node_id: p.node_id, ...(p.position != null ? { position: p.position } : {}) } : p;
  }
  return { mode: 'merge', target_exam_id: draft.targetId, preset_resolutions, duplicates, nodes: draft.nodes, placements };
}

export function unresolved(draft: Draft, job: ImportJob): string[] {
  const out: string[] = [];
  for (const d of job.conflicts?.duplicates ?? []) {
    if (!draft.duplicates[d.question_id]) out.push(`Choose what to do with the duplicate question "${d.title}" (${d.question_id}).`);
  }
  for (const p of presetsNeedingResolution(job)) {
    const c = draft.presets[p.ref];
    if (!c) out.push(`Resolve the grading preset conflict for ${p.ref}.`);
    else if (c.kind === 'import_as' && !KEY_RE.test(c.key)) out.push(`Enter a valid new key for ${p.ref} (lowercase letters, digits, "-" and "_").`);
  }
  if (draft.mode === 'merge') {
    if (!draft.targetId) out.push('Choose the draft examination to merge into.');
    for (const [id, c] of Object.entries(draft.nodes)) if (c.action === 'existing' && !c.node_id) out.push(`Choose the existing node for "${id}".`);
  }
  return out;
}

// --- Tree helpers -----------------------------------------------------------------------------

export function* walkQuestions(entries: Entry[]): Generator<{ q: QuestionEntry; groupId: string | null }> {
  for (const e of entries) {
    if (e.kind === 'question') yield { q: e, groupId: null };
    else for (const q of e.questions) yield { q, groupId: e.id };
  }
}

export interface FlatTarget {
  id: string;
  label: string;
  kind: 'section' | 'subsection';
  node: TargetNode;
}

export function flattenTarget(sections: TargetNode[]): FlatTarget[] {
  const out: FlatTarget[] = [];
  for (const s of sections) {
    out.push({ id: s.id, label: s.title, kind: 'section', node: s });
    for (const c of s.subsections ?? []) out.push({ id: c.id, label: `${s.title} › ${c.title}`, kind: 'subsection', node: c });
  }
  return out;
}

export interface Summary {
  total: number;
  added: number;
  copies: number;
  reused: number;
  skipped: number;
  newSections: number;
  newSubsections: number;
  presetsCreated: number;
}

type Container = { action: 'create' } | { action: 'existing'; node_id: string } | { action: 'skip' };

/** What a commit would do, computed from the decisions (the server remains the authority). */
export function summarise(draft: Draft, job: ImportJob): Summary {
  const s: Summary = { total: 0, added: 0, copies: 0, reused: 0, skipped: 0, newSections: 0, newSubsections: 0, presetsCreated: 0 };
  const dupById = new Map<string, Duplicate>((job.conflicts?.duplicates ?? []).map((d) => [d.question_id, d]));
  const merge = draft.mode === 'merge';

  const visitNode = (node: TreeNode, parent: Container | null) => {
    const own = merge ? draft.nodes[node.id] : undefined;
    const inherited: Container = parent?.action === 'skip' ? { action: 'skip' } : { action: 'create' };
    const container: Container = own ?? inherited;
    let placedHere = 0;
    for (const entry of node.entries) {
      const groupPlacement = merge ? draft.placements[entry.id] : undefined;
      for (const { q } of walkQuestions([entry])) {
        s.total += 1;
        const memberPlacement = merge ? draft.placements[q.id] : undefined;
        const placement = memberPlacement?.action === 'skip' ? memberPlacement : groupPlacement ?? memberPlacement;
        const skippedByPlacement = placement?.action === 'skip';
        const skippedByContainer = (!placement || placement.action === 'default') && container.action === 'skip';
        const dup = dupById.get(q.id);
        const dupChoice = dup ? draft.duplicates[q.id] : undefined;
        if (skippedByPlacement || skippedByContainer || dupChoice === 'skip') {
          s.skipped += 1;
          continue;
        }
        if (dupChoice === 'use_existing') s.reused += 1;
        else if (dupChoice === 'copy') { s.copies += 1; s.added += 1; }
        else s.added += 1;
        if (!placement || placement.action === 'default') placedHere += 1;
      }
    }
    if (merge && container.action === 'create' && placedHere > 0) {
      if (node.kind === 'section') s.newSections += 1;
      else s.newSubsections += 1;
    }
    for (const sub of node.subsections ?? []) visitNode(sub, container);
    if (node.kind === 'subsection') return;
  };
  for (const section of job.tree?.sections ?? []) visitNode(section, null);

  s.presetsCreated = (job.conflicts?.presets ?? []).filter((p) => p.status === 'new').length;
  for (const p of presetsNeedingResolution(job)) if (draft.presets[p.ref]?.kind === 'import_as') s.presetsCreated += 1;
  return s;
}
