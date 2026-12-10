import {
  DndContext, DragOverlay, KeyboardSensor, PointerSensor, useDraggable, useDroppable, useSensor, useSensors,
  type DragEndEvent, type DragStartEvent,
} from '@dnd-kit/core';
import { useState } from 'react';
import { QUESTION_TYPE_LABELS } from '@/lib/types';
import type { Entry, QuestionEntry, TargetNode, TreeNode } from '../types';
import { flattenTarget, type Draft, type FlatTarget, type NodeChoice, type Placement } from './commitModel';

interface Props {
  tree: TreeNode[];
  target: TargetNode[];
  draft: Draft;
  onNode: (id: string, choice: NodeChoice | undefined) => void;
  onPlacement: (id: string, p: Placement | undefined) => void;
}

/**
 * Two panes: imported content (left) and the target draft (right). Decisions can be made by
 * dragging a left-hand row onto a right-hand node (or onto an existing item to insert before it),
 * or with the select controls on every row, which are the keyboard and touch alternative.
 */
export function MergeWorkspace({ tree, target, draft, onNode, onPlacement }: Props) {
  const flat = flattenTarget(target);
  const [dragging, setDragging] = useState<string | null>(null);
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }), useSensor(KeyboardSensor));

  const onDragEnd = (e: DragEndEvent) => {
    setDragging(null);
    const src = e.active.data.current as { kind: string; id: string } | undefined;
    const dst = e.over?.data.current as { nodeId: string; position?: number } | undefined;
    if (!src || !dst) return;
    if (src.kind === 'section' || src.kind === 'subsection') onNode(src.id, { action: 'existing', node_id: dst.nodeId });
    else onPlacement(src.id, { action: 'existing', node_id: dst.nodeId, ...(dst.position != null ? { position: dst.position } : {}) });
  };

  return (
    <DndContext sensors={sensors} onDragStart={(e: DragStartEvent) => setDragging(String((e.active.data.current as { title?: string })?.title ?? ''))} onDragEnd={onDragEnd} onDragCancel={() => setDragging(null)}>
      <div className="ops-merge">
        <section aria-labelledby="left-title" className="ops-pane">
          <h3 id="left-title">Imported content</h3>
          <p className="ops-hint">Drag a row onto a node on the right, or use its selects.</p>
          <ul className="ops-tree">
            {tree.map((s) => (
              <ImportedNode key={s.id} node={s} flat={flat} draft={draft} onNode={onNode} onPlacement={onPlacement} parentSkipped={false} />
            ))}
          </ul>
        </section>
        <section aria-labelledby="right-title" className="ops-pane">
          <h3 id="right-title">Target draft</h3>
          <p className="ops-hint">Drop onto a section or subsection to append, or onto an item to insert before it.</p>
          {target.length === 0 && <p className="text-sm text-soft">The draft has no sections yet; imported sections will be created.</p>}
          <ul className="ops-tree">
            {target.map((s) => (
              <TargetBranch key={s.id} node={s} draft={draft} tree={tree} />
            ))}
          </ul>
        </section>
      </div>
      <DragOverlay>{dragging ? <div className="ops-drag-chip">{dragging}</div> : null}</DragOverlay>
    </DndContext>
  );
}

// --- Left pane --------------------------------------------------------------------------------

function Handle({ id, kind, title }: { id: string; kind: string; title: string }) {
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({ id: `${kind}:${id}`, data: { kind, id, title } });
  return (
    <button
      type="button" ref={setNodeRef}
      className={`btn btn-quiet btn-icon ops-handle ${isDragging ? 'is-dragging' : ''}`}
      aria-label={`Drag ${title}`}
      {...attributes} {...listeners}
    >
      <svg width="12" height="16" viewBox="0 0 12 16" aria-hidden="true"><path d="M3 3h2M7 3h2M3 8h2M7 8h2M3 13h2M7 13h2" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>
    </button>
  );
}

function targetValue(c: { action: string; node_id?: string } | undefined, fallback: string): string {
  if (!c) return fallback;
  return c.action === 'existing' ? `node:${c.node_id}` : c.action;
}

function ImportedNode({ node, flat, draft, onNode, onPlacement, parentSkipped }: {
  node: TreeNode; flat: FlatTarget[]; draft: Draft; parentSkipped: boolean;
  onNode: Props['onNode']; onPlacement: Props['onPlacement'];
}) {
  const choice = draft.nodes[node.id];
  const skipped = choice?.action === 'skip' || (parentSkipped && !choice);
  const noun = node.kind === 'section' ? 'section' : 'subsection';
  return (
    <li>
      <div className={`ops-node-row ${skipped ? 'is-skipped' : ''}`}>
        <Handle id={node.id} kind={node.kind} title={node.title} />
        <span className="ops-node-title"><span className="eyebrow">{noun}</span> {node.title}</span>
        <select
          className="select ops-where" aria-label={`What to do with ${noun} ${node.title}`}
          value={targetValue(choice, 'create')}
          onChange={(e) => {
            const v = e.target.value;
            onNode(node.id, v === 'create' ? undefined : v === 'skip' ? { action: 'skip' } : { action: 'existing', node_id: v.slice(5) });
          }}
        >
          <option value="create">Create new {noun}</option>
          <option value="skip">Skip this {noun}</option>
          {flat.map((t) => <option key={t.id} value={`node:${t.id}`}>Use existing: {t.label}</option>)}
        </select>
      </div>
      <ul className="ops-tree">
        {node.entries.map((e) => (
          <ImportedEntry key={e.id} entry={e} flat={flat} draft={draft} onPlacement={onPlacement} skipped={skipped} />
        ))}
        {(node.subsections ?? []).map((sub) => (
          <ImportedNode key={sub.id} node={sub} flat={flat} draft={draft} onNode={onNode} onPlacement={onPlacement} parentSkipped={skipped} />
        ))}
      </ul>
    </li>
  );
}

function PlacementControls({ id, title, flat, draft, onPlacement, allowMove, skipped }: {
  id: string; title: string; flat: FlatTarget[]; draft: Draft; onPlacement: Props['onPlacement']; allowMove: boolean; skipped: boolean;
}) {
  const p = draft.placements[id];
  const node = p?.action === 'existing' ? flat.find((t) => t.id === p.node_id) : undefined;
  return (
    <>
      <select
        className="select ops-where" aria-label={`Placement of ${title}`}
        value={targetValue(p, 'default')}
        onChange={(e) => {
          const v = e.target.value;
          onPlacement(id, v === 'default' ? undefined : v === 'skip' ? { action: 'skip' } : { action: 'existing', node_id: v.slice(5) });
        }}
      >
        <option value="default">{skipped ? 'Follows its skipped section' : 'Default (follow its section)'}</option>
        <option value="skip">Skip</option>
        {allowMove && flat.map((t) => <option key={t.id} value={`node:${t.id}`}>Place into: {t.label}</option>)}
      </select>
      {p?.action === 'existing' && node && (
        <select
          className="select ops-pos" aria-label={`Position of ${title} in ${node.label}`}
          value={p.position ?? ''}
          onChange={(e) => onPlacement(id, { ...p, position: e.target.value === '' ? undefined : Number(e.target.value) })}
        >
          <option value="">At the end</option>
          {node.node.items.map((it, i) => <option key={it.item_id} value={i}>Before {i + 1}. {it.question.title}</option>)}
        </select>
      )}
    </>
  );
}

function ImportedEntry({ entry, flat, draft, onPlacement, skipped }: {
  entry: Entry; flat: FlatTarget[]; draft: Draft; onPlacement: Props['onPlacement']; skipped: boolean;
}) {
  const placement = draft.placements[entry.id];
  const dim = placement?.action === 'skip' || (skipped && !placement);
  if (entry.kind === 'question') return <QuestionRow q={entry} flat={flat} draft={draft} onPlacement={onPlacement} allowMove dim={dim} skipped={skipped} />;
  return (
    <li>
      <div className={`ops-node-row ${dim ? 'is-skipped' : ''}`}>
        <Handle id={entry.id} kind="group" title={entry.title} />
        <span className="ops-node-title"><span className="eyebrow">passage group</span> {entry.title}</span>
        <PlacementControls id={entry.id} title={`group ${entry.title}`} flat={flat} draft={draft} onPlacement={onPlacement} allowMove skipped={skipped} />
      </div>
      <ul className="ops-tree">
        {entry.questions.map((q) => (
          <QuestionRow key={q.id} q={q} flat={flat} draft={draft} onPlacement={onPlacement} allowMove={false} dim={dim || draft.placements[q.id]?.action === 'skip'} skipped={skipped} member />
        ))}
      </ul>
      <p className="ops-hint ml-8">A group moves as one block; its questions can only be skipped individually.</p>
    </li>
  );
}

function QuestionRow({ q, flat, draft, onPlacement, allowMove, dim, skipped, member }: {
  q: QuestionEntry; flat: FlatTarget[]; draft: Draft; onPlacement: Props['onPlacement']; allowMove: boolean; dim: boolean; skipped: boolean; member?: boolean;
}) {
  return (
    <li>
      <div className={`ops-node-row ${dim ? 'is-skipped' : ''}`}>
        {allowMove && !member ? <Handle id={q.id} kind="question" title={q.title} /> : <span className="ops-handle-space" />}
        <span className="ops-node-title">
          {q.title} <span className="text-xs text-mute">{QUESTION_TYPE_LABELS[q.type]?.replace(/ \(.*\)/, '')}</span>
          {q.duplicate && <span className="tag tag-warning ml-1">Duplicate</span>}
        </span>
        <PlacementControls id={q.id} title={`question ${q.title}`} flat={flat} draft={draft} onPlacement={onPlacement} allowMove={allowMove} skipped={skipped} />
      </div>
    </li>
  );
}

// --- Right pane -------------------------------------------------------------------------------

function TargetBranch({ node, draft, tree }: { node: TargetNode; draft: Draft; tree: TreeNode[] }) {
  return (
    <li>
      <TargetNodeBox node={node} draft={draft} tree={tree} />
      {(node.subsections ?? []).length > 0 && (
        <ul className="ops-tree">
          {node.subsections!.map((c) => <li key={c.id}><TargetNodeBox node={c} draft={draft} tree={tree} /></li>)}
        </ul>
      )}
    </li>
  );
}

function TargetNodeBox({ node, draft, tree }: { node: TargetNode; draft: Draft; tree: TreeNode[] }) {
  const { setNodeRef, isOver } = useDroppable({ id: `node:${node.id}`, data: { nodeId: node.id } });
  const incoming = incomingTitles(node.id, draft, tree);
  return (
    <div ref={setNodeRef} className={`ops-target ${isOver ? 'is-over' : ''}`}>
      <div className="ops-node-title"><span className="eyebrow">{node.kind}</span> {node.title}</div>
      <ol className="ops-items">
        {node.items.map((it, i) => <TargetItemRow key={it.item_id} nodeId={node.id} index={i} title={it.question.title} />)}
      </ol>
      {incoming.length > 0 && (
        <ul className="ops-incoming" aria-label={`Incoming into ${node.title}`}>
          {incoming.map((t) => <li key={t}>+ {t}</li>)}
        </ul>
      )}
    </div>
  );
}

function TargetItemRow({ nodeId, index, title }: { nodeId: string; index: number; title: string }) {
  const { setNodeRef, isOver } = useDroppable({ id: `pos:${nodeId}:${index}`, data: { nodeId, position: index } });
  return <li ref={setNodeRef} className={isOver ? 'is-over' : ''}>{title}</li>;
}

/** Titles of imported entries that are currently directed into `nodeId`. */
function incomingTitles(nodeId: string, draft: Draft, tree: TreeNode[]): string[] {
  const out: string[] = [];
  const visit = (n: TreeNode) => {
    const own = draft.nodes[n.id];
    if (own?.action === 'existing' && own.node_id === nodeId) out.push(`${n.title} (all, unless placed elsewhere)`);
    for (const e of n.entries) {
      const p = draft.placements[e.id];
      if (p?.action === 'existing' && p.node_id === nodeId) {
        out.push(`${e.title}${p.position != null ? ` (before item ${p.position + 1})` : ''}`);
      }
    }
    (n.subsections ?? []).forEach(visit);
  };
  tree.forEach(visit);
  return out;
}
