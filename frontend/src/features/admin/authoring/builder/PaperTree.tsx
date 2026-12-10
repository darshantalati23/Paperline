/**
 * Left pane: sections -> subsections -> questions.
 *
 * Reordering works three ways so nobody is forced to drag:
 *  1. pointer drag (grab the handle),
 *  2. keyboard drag (focus the handle, Space, arrows, Space) with live announcements,
 *  3. buttons on the selected question: Move up / down, "Move to…" any section.
 * Dragging is multi-container: a question can be dropped into any section or
 * subsection, including empty ones.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import {
  DndContext, KeyboardSensor, PointerSensor, closestCenter, useDroppable, useSensor, useSensors,
  type DragEndEvent, type DragOverEvent, type DragStartEvent,
} from '@dnd-kit/core';
import { SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { QUESTION_TYPE_LABELS } from '@/lib/types';
import { Icon, ICONS, Menu, MenuItem, arrayMove } from '../editor/common';
import type { Tree, TreeItem, TreeNode } from '../types';
import {
  allNodes, containersOf, findNodeOfItem, itemsById, moveItemTo, nodePath, numberItems, rangeBetween, repairGroups, shiftItem, shiftNode,
  visibleOrder, withContainers,
} from './layout';
import { policyChips } from './policies';

const TYPE_SHORT: Record<string, string> = {
  mcq: 'MCQ', msq: 'MSQ', true_false: 'T/F', numerical: 'Num', text: 'Text', matching: 'Match', ordering: 'Order', multi_numerical: 'Multi-num',
};

export interface PaperTreeProps {
  tree: Tree;
  selectedQuestionId: string | null;
  readOnly: boolean;
  sectional: boolean;
  onSelect: (questionId: string) => void;
  onLayout: (next: Tree, notes?: string[]) => void;
  selection: Set<string>;
  onSelection: (next: Set<string>) => void;
  onVariant: (item: TreeItem, key: string) => void;
  onAddQuestion: (nodeId: string) => void;
  onAddFromBank: (nodeId: string) => void;
  onAddNode: (parentId: string | null) => void;
  onEditNode: (node: TreeNode) => void;
  onPin: (item: TreeItem) => void;
  onRemove: (item: TreeItem) => void;
}

export function PaperTree(props: PaperTreeProps) {
  const { tree, readOnly } = props;
  const [containers, setContainers] = useState(() => containersOf(tree));
  const [activeId, setActiveId] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const dragging = useRef(false);
  const anchor = useRef<string | null>(null);

  /** Apply a finished move: keep passage groups together, then hand the tree to the page. */
  const commitMove = (moved: string, nextContainers: Record<string, string[]>) => {
    const { containers: fixed, notes } = repairGroups(tree, nextContainers, moved);
    setContainers(fixed);
    if (JSON.stringify(fixed) !== JSON.stringify(containersOf(tree))) props.onLayout(withContainers(tree, fixed), notes);
  };
  const moveWith = (moved: string, next: Tree) => commitMove(moved, containersOf(next));

  const toggleSelect = (itemId: string, shift: boolean) => {
    const next = new Set(props.selection);
    if (shift && anchor.current && anchor.current !== itemId) {
      for (const id of rangeBetween(visibleOrder(tree, collapsed), anchor.current, itemId)) next.add(id);
    } else if (next.has(itemId)) next.delete(itemId);
    else next.add(itemId);
    anchor.current = itemId;
    props.onSelection(next);
  };
  const toggleNode = (ids: string[], on: boolean) => {
    const next = new Set(props.selection);
    for (const id of ids) on ? next.add(id) : next.delete(id);
    props.onSelection(next);
  };

  useEffect(() => {
    if (!dragging.current) setContainers(containersOf(tree));
  }, [tree]);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const byId = useMemo(() => itemsById(tree), [tree]);
  const numbers = useMemo(() => numberItems(tree), [tree]);
  const label = (id: unknown) => {
    const item = byId[String(id)];
    return item ? `question ${numbers[item.item_id]}${item.question.title ? `, ${item.question.title}` : ''}` : 'item';
  };
  const nodeName = (id: unknown) => nodePath(tree, String(id)) || 'an empty position';

  const findContainer = (id: string): string | undefined => (id in containers ? id : findNodeOfItem(containers, id));

  const onDragStart = (e: DragStartEvent) => {
    dragging.current = true;
    setActiveId(String(e.active.id));
  };
  const onDragOver = ({ active, over }: DragOverEvent) => {
    if (!over) return;
    const activeC = findContainer(String(active.id));
    const overC = findContainer(String(over.id));
    if (!activeC || !overC || activeC === overC) return;
    setContainers((prev) => {
      const from = prev[activeC].filter((i) => i !== active.id);
      const target = prev[overC].slice();
      const overIndex = target.indexOf(String(over.id));
      let index: number;
      if (over.id in prev) index = target.length;
      else {
        const below = active.rect.current.translated && active.rect.current.translated.top > over.rect.top + over.rect.height / 2;
        index = overIndex + (below ? 1 : 0);
      }
      target.splice(index, 0, String(active.id));
      return { ...prev, [activeC]: from, [overC]: target };
    });
  };
  const finish = (e: DragEndEvent | null) => {
    dragging.current = false;
    setActiveId(null);
    if (!e || !e.over) {
      setContainers(containersOf(tree));
      return;
    }
    const activeC = findContainer(String(e.active.id));
    const overC = findContainer(String(e.over.id));
    let next = containers;
    if (activeC && overC && activeC === overC) {
      const from = containers[activeC].indexOf(String(e.active.id));
      const to = e.over.id in containers ? containers[activeC].length - 1 : containers[activeC].indexOf(String(e.over.id));
      if (from !== to && to >= 0) next = { ...containers, [activeC]: arrayMove(containers[activeC], from, to) };
    }
    commitMove(String(e.active.id), next);
  };

  const view = useMemo(() => withContainers(tree, containers), [tree, containers]);
  const hasQuestions = allNodes(tree).some((n) => n.items.length);

  if (tree.sections.length === 0) {
    return (
      <div className="p-4">
        <p className="font-medium">No sections yet</p>
        <p className="mt-1 text-sm text-soft">A paper is made of sections that hold questions. Start with one.</p>
        {!readOnly && <button type="button" className="btn btn-primary mt-3" onClick={() => props.onAddNode(null)}>Add a section</button>}
      </div>
    );
  }

  const moveTargets = allNodes(tree).map((n) => ({ id: n.id, label: nodePath(tree, n.id) }));

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={closestCenter}
      onDragStart={onDragStart}
      onDragOver={onDragOver}
      onDragEnd={finish}
      onDragCancel={() => finish(null)}
      accessibility={{
        screenReaderInstructions: {
          draggable: 'To move a question, press space on its handle, use the arrow keys to choose a new position, then press space to drop or escape to cancel. Move up, move down and Move to buttons are also available.',
        },
        announcements: {
          onDragStart: ({ active }) => `Picked up ${label(active.id)}.`,
          onDragOver: ({ active, over }) => {
            if (!over) return `${label(active.id)} is not over a drop position.`;
            const c = findContainer(String(over.id));
            return `${label(active.id)} is over ${c ? nodeName(c) : 'a position'}.`;
          },
          onDragEnd: ({ active, over }) => {
            const c = over ? findContainer(String(over.id)) : undefined;
            return c ? `Dropped ${label(active.id)} in ${nodeName(c)}.` : `${label(active.id)} was not moved.`;
          },
          onDragCancel: ({ active }) => `Cancelled. ${label(active.id)} returned to its place.`,
        },
      }}
    >
      <div role="tree" aria-label="Paper structure">
        {view.sections.map((section, si) => {
          const isCollapsed = collapsed.has(section.id);
          const total = section.items.length + (section.subsections ?? []).reduce((n, c) => n + c.items.length, 0);
          return (
            <div key={section.id} className="au-node" role="treeitem" aria-expanded={!isCollapsed} aria-selected={false}>
              <NodeHeader
                node={section}
                count={total}
                selected={nodeSelection([...section.items, ...(section.subsections ?? []).flatMap((c) => c.items)].map((i) => i.item_id), props.selection)}
                onSelectAll={(on) => toggleNode([...section.items, ...(section.subsections ?? []).flatMap((c) => c.items)].map((i) => i.item_id), on)}
                collapsed={isCollapsed}
                onToggle={() => setCollapsed((s) => { const n = new Set(s); n.has(section.id) ? n.delete(section.id) : n.add(section.id); return n; })}
                onEdit={() => props.onEditNode(section)}
                readOnly={readOnly}
                sectional={props.sectional}
                menu={(close) => (
                  <>
                    <MenuItem onSelect={() => { close(); props.onAddQuestion(section.id); }}>Add new question</MenuItem>
                    <MenuItem onSelect={() => { close(); props.onAddFromBank(section.id); }}>Add from question bank</MenuItem>
                    <MenuItem onSelect={() => { close(); props.onAddNode(section.id); }}>Add subsection</MenuItem>
                    <MenuItem onSelect={() => { close(); props.onEditNode(section); }}>Section settings…</MenuItem>
                    <MenuItem disabled={si === 0} onSelect={() => { close(); props.onLayout(shiftNode(tree, section.id, -1)); }}>Move section up</MenuItem>
                    <MenuItem disabled={si === view.sections.length - 1} onSelect={() => { close(); props.onLayout(shiftNode(tree, section.id, 1)); }}>Move section down</MenuItem>
                  </>
                )}
              />
              {!isCollapsed && (
                <>
                  <Container node={section} {...props} onToggleSelect={toggleSelect} onMoveWith={moveWith} view={view} numbers={numbers} moveTargets={moveTargets} activeId={activeId} />
                  {(section.subsections ?? []).map((sub, ci) => {
                    const subCollapsed = collapsed.has(sub.id);
                    return (
                      <div key={sub.id} role="group" aria-label={sub.title}>
                        <NodeHeader
                          node={sub}
                          sub
                          count={sub.items.length}
                          selected={nodeSelection(sub.items.map((i) => i.item_id), props.selection)}
                          onSelectAll={(on) => toggleNode(sub.items.map((i) => i.item_id), on)}
                          collapsed={subCollapsed}
                          onToggle={() => setCollapsed((s) => { const n = new Set(s); n.has(sub.id) ? n.delete(sub.id) : n.add(sub.id); return n; })}
                          onEdit={() => props.onEditNode(sub)}
                          readOnly={readOnly}
                          sectional={false}
                          menu={(close) => (
                            <>
                              <MenuItem onSelect={() => { close(); props.onAddQuestion(sub.id); }}>Add new question</MenuItem>
                              <MenuItem onSelect={() => { close(); props.onAddFromBank(sub.id); }}>Add from question bank</MenuItem>
                              <MenuItem onSelect={() => { close(); props.onEditNode(sub); }}>Subsection settings…</MenuItem>
                              <MenuItem disabled={ci === 0} onSelect={() => { close(); props.onLayout(shiftNode(tree, sub.id, -1)); }}>Move subsection up</MenuItem>
                              <MenuItem disabled={ci === (section.subsections?.length ?? 1) - 1} onSelect={() => { close(); props.onLayout(shiftNode(tree, sub.id, 1)); }}>Move subsection down</MenuItem>
                            </>
                          )}
                        />
                        {!subCollapsed && <Container node={sub} inSub {...props} onToggleSelect={toggleSelect} onMoveWith={moveWith} view={view} numbers={numbers} moveTargets={moveTargets} activeId={activeId} />}
                      </div>
                    );
                  })}
                </>
              )}
            </div>
          );
        })}
      </div>
      {!readOnly && (
        <div className="p-3">
          <button type="button" className="btn btn-sm" onClick={() => props.onAddNode(null)}><Icon d={ICONS.plus} /> Add section</button>
        </div>
      )}
      {!hasQuestions && !readOnly && (
        <p className="px-3 pb-4 text-xs text-mute">Use the <span aria-hidden="true">⋯</span><span className="sr-only">more actions</span> menu on a section to add questions.</p>
      )}
    </DndContext>
  );
}

function NodeHeader({
  node, count, collapsed, onToggle, onEdit, readOnly, sectional, sub = false, menu, selected, onSelectAll,
}: {
  node: TreeNode; count: number; collapsed: boolean; onToggle: () => void; onEdit: () => void; readOnly: boolean;
  sectional: boolean; sub?: boolean; menu: (close: () => void) => React.ReactNode;
  selected: 'none' | 'some' | 'all'; onSelectAll: (on: boolean) => void;
}) {
  const chips = policyChips(node.settings);
  return (
    <div className={`au-node-head ${sub ? 'sub' : ''}`}>
      <button
        type="button"
        className="btn btn-quiet btn-icon !h-6 !w-6"
        aria-label={`${collapsed ? 'Expand' : 'Collapse'} ${node.title || 'section'}`}
        aria-expanded={!collapsed}
        onClick={onToggle}
      >
        <Icon d={collapsed ? ICONS.chevronR : ICONS.chevronD} />
      </button>
      {!readOnly && count > 0 && (
        <input
          type="checkbox"
          className="au-check"
          aria-label={`Select all questions in ${node.title || 'this part'}`}
          checked={selected === 'all'}
          ref={(el) => { if (el) el.indeterminate = selected === 'some'; }}
          onChange={(e) => onSelectAll(e.target.checked)}
        />
      )}
      <button type="button" className="au-node-title" onClick={onEdit} title={`${node.title} — open settings`} style={sub ? { fontWeight: 500 } : undefined}>
        {node.title || 'Untitled'}
      </button>
      {sectional && !sub && <span className="text-xs text-mute tabular" title="Section time limit">{node.duration_seconds ? `${Math.round(node.duration_seconds / 60)} min` : 'no time'}</span>}
      <span className="text-xs text-mute tabular" aria-label={`${count} questions`}>{count}</span>
      {!readOnly && <Menu label={`Actions for ${node.title || 'section'}`} align="right">{menu}</Menu>}
      {chips.length > 0 && (
        <ul className="au-chips" aria-label={`Policies of ${node.title || 'this part'}`}>
          {chips.map((c) => <li key={c.text} className="au-chip" title={c.title}>{c.text}</li>)}
        </ul>
      )}
    </div>
  );
}

const nodeSelection = (ids: string[], sel: Set<string>): 'none' | 'some' | 'all' => {
  const n = ids.filter((i) => sel.has(i)).length;
  return n === 0 ? 'none' : n === ids.length ? 'all' : 'some';
};

function Container({
  node, view, numbers, moveTargets, activeId, inSub = false, onToggleSelect, onMoveWith, ...props
}: PaperTreeProps & {
  node: TreeNode; view: Tree; numbers: Record<string, number>; moveTargets: { id: string; label: string }[];
  activeId: string | null; inSub?: boolean; onToggleSelect: (itemId: string, shift: boolean) => void;
  onMoveWith: (movedId: string, next: Tree) => void;
}) {
  const current = allNodes(view).find((n) => n.id === node.id) ?? node;
  // Only empty containers are drop targets themselves; otherwise the rows decide the position
  // (this also keeps keyboard dragging from landing on the container instead of a neighbour).
  const { setNodeRef, isOver } = useDroppable({ id: node.id, disabled: current.items.length > 0 });
  return (
    <SortableContext id={node.id} items={current.items.map((i) => i.item_id)} strategy={verticalListSortingStrategy}>
      <div ref={setNodeRef} role="group" aria-label={`Questions in ${node.title}`}>
        {current.items.length === 0 && (
          <div className={`au-dropzone ${isOver ? 'over' : ''}`}>{props.readOnly ? 'No questions' : 'No questions. Drop one here or use the ⋯ menu.'}</div>
        )}
        {current.items.map((item) => (
          <QuestionRow
            key={item.item_id}
            item={item}
            number={numbers[item.item_id]}
            inSub={inSub}
            selected={props.selectedQuestionId === item.question.id}
            checked={props.selection.has(item.item_id)}
            onCheck={(shift) => onToggleSelect(item.item_id, shift)}
            onVariant={(key) => props.onVariant(item, key)}
            inGroup={Boolean(item.question.group_id)}
            dragging={activeId === item.item_id}
            readOnly={props.readOnly}
            onSelect={() => props.onSelect(item.question.id)}
            actions={{
              up: () => onMoveWith(item.item_id, shiftItem(view, item.item_id, -1)),
              down: () => onMoveWith(item.item_id, shiftItem(view, item.item_id, 1)),
              moveTo: (nodeId) => onMoveWith(item.item_id, moveItemTo(view, item.item_id, nodeId)),
              pin: () => props.onPin(item),
              remove: () => props.onRemove(item),
              isFirst: current.items[0] === item,
              isLast: current.items[current.items.length - 1] === item,
              currentNode: node.id,
              targets: moveTargets,
            }}
          />
        ))}
      </div>
    </SortableContext>
  );
}

interface RowActions {
  up: () => void; down: () => void; moveTo: (nodeId: string) => void; pin: () => void; remove: () => void;
  isFirst: boolean; isLast: boolean; currentNode: string; targets: { id: string; label: string }[];
}

function QuestionRow({
  item, number, inSub, selected, checked, onCheck, onVariant, inGroup, dragging, readOnly, onSelect, actions,
}: {
  item: TreeItem; number: number; inSub: boolean; selected: boolean; checked: boolean; onCheck: (shift: boolean) => void;
  onVariant: (key: string) => void; inGroup: boolean; dragging: boolean; readOnly: boolean;
  onSelect: () => void; actions: RowActions;
}) {
  const [variantDraft, setVariantDraft] = useState(item.variant_key ?? '');
  useEffect(() => setVariantDraft(item.variant_key ?? ''), [item.variant_key]);
  const { attributes, listeners, setNodeRef, transform, transition } = useSortable({ id: item.item_id, disabled: readOnly });
  const q = item.question;
  const text = q.title || (q.snippet ?? '').replace(/\s+/g, ' ').trim() || 'Untitled question';
  return (
    <div>
      {/* Only the row itself is the sortable node: if the action strip below it were
          included, a selected row would be several times taller than its neighbours and
          keyboard dragging could not find a neighbour to swap with. */}
      <div
        ref={setNodeRef}
        style={{ transform: CSS.Transform.toString(transform), transition }}
        className={`au-q ${inSub ? 'in-sub' : ''} ${dragging ? 'au-dragging' : ''}`}
        aria-current={selected}
        role="treeitem"
        aria-selected={selected}
      >
        {!readOnly && (
          <input
            type="checkbox"
            className="au-check mt-[5px]"
            aria-label={`Select question ${number}`}
            checked={checked}
            onChange={() => undefined}
            onClick={(e) => onCheck(e.shiftKey)}
          />
        )}
        {!readOnly && (
          <button type="button" className="au-handle" aria-label={`Reorder question ${number}. Space to lift, arrow keys to move.`} {...attributes} {...listeners}>
            <Icon d={ICONS.grip} />
          </button>
        )}
        <span className="mt-0.5 w-6 shrink-0 text-right text-xs font-semibold tabular text-soft">{number}</span>
        <button type="button" className="au-q-main" onClick={onSelect}>
          <span className="au-q-title">{text}</span>
          <span className="au-q-meta">
            <span title={QUESTION_TYPE_LABELS[q.type]}>{TYPE_SHORT[q.type]}</span>
            {item.pin_position && <span className="au-chip au-chip-pin" title="Pinned: always delivered, and kept at its position when shuffling"><Icon d={ICONS.pin} size={10} /> pinned</span>}
            {item.variant_key && <span className="au-chip" title={`Variant key: questions sharing "${item.variant_key}" are alternatives; one is delivered`}>var {item.variant_key}</span>}
            {inGroup && <span className="au-chip" title="Part of a passage group: these questions always stay together">passage</span>}
            {q.error_count > 0 && (
              <span className="au-errdot" title={`${q.error_count} problem${q.error_count === 1 ? '' : 's'} to fix`}>
                <Icon d={ICONS.warn} size={11} />{q.error_count}<span className="sr-only"> problems to fix</span>
              </span>
            )}
          </span>
        </button>
      </div>
      {selected && !readOnly && !dragging && (
        <div className="au-qactions" role="toolbar" aria-label={`Actions for question ${number}`}>
          <button type="button" className="btn btn-sm" disabled={actions.isFirst} onClick={actions.up} aria-label="Move question up"><Icon d={ICONS.up} /> Up</button>
          <button type="button" className="btn btn-sm" disabled={actions.isLast} onClick={actions.down} aria-label="Move question down"><Icon d={ICONS.down} /> Down</button>
          <select
            className="select !h-7 !w-auto max-w-[130px] !text-xs"
            aria-label="Move question to another section"
            value=""
            onChange={(e) => e.target.value && actions.moveTo(e.target.value)}
          >
            <option value="">Move to…</option>
            {actions.targets.filter((t) => t.id !== actions.currentNode).map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
          </select>
          <button type="button" className="btn btn-sm" aria-pressed={item.pin_position} onClick={actions.pin} title="Keep this question at its position when the paper is shuffled">
            <Icon d={ICONS.pin} /> {item.pin_position ? 'Pinned' : 'Pin'}
          </button>
          <form className="flex items-center gap-1" onSubmit={(e) => { e.preventDefault(); onVariant(variantDraft.trim()); }}>
            <input className="input !h-7 !w-24 !text-xs" aria-label="Variant key of this question" placeholder="Variant key" maxLength={40} value={variantDraft} onChange={(e) => setVariantDraft(e.target.value)} />
            <button type="submit" className="btn btn-sm" disabled={variantDraft.trim() === (item.variant_key ?? '')}>Set</button>
          </form>
          <button type="button" className="btn btn-sm btn-danger" onClick={actions.remove} title="Removes it from this paper; it stays in the question bank">Remove</button>
        </div>
      )}
    </div>
  );
}
