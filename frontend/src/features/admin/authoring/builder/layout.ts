/** Pure helpers over the paper tree (no network, easy to reason about). */
import type { LayoutPayload } from '../client';
import type { Question, Tree, TreeItem, TreeNode } from '../types';

export const allNodes = (tree: Tree): TreeNode[] => tree.sections.flatMap((s) => [s, ...(s.subsections ?? [])]);

export function toLayout(tree: Tree): LayoutPayload {
  return {
    sections: tree.sections.map((s) => ({
      id: s.id,
      items: s.items.map((i) => i.item_id),
      subsections: (s.subsections ?? []).map((c) => ({ id: c.id, items: c.items.map((i) => i.item_id) })),
    })),
  };
}

/** node id -> ordered item ids (sections hold their direct questions). */
export function containersOf(tree: Tree): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  for (const n of allNodes(tree)) out[n.id] = n.items.map((i) => i.item_id);
  return out;
}

export function itemsById(tree: Tree): Record<string, TreeItem> {
  const out: Record<string, TreeItem> = {};
  for (const n of allNodes(tree)) for (const i of n.items) out[i.item_id] = i;
  return out;
}

/** Rebuild a tree whose item membership/order follows `containers`. */
export function withContainers(tree: Tree, containers: Record<string, string[]>): Tree {
  const byId = itemsById(tree);
  const fill = (n: TreeNode): TreeNode => ({ ...n, items: (containers[n.id] ?? []).map((id) => byId[id]).filter(Boolean) });
  return { ...tree, sections: tree.sections.map((s) => ({ ...fill(s), subsections: (s.subsections ?? []).map(fill) })) };
}

export function findNodeOfItem(containers: Record<string, string[]>, itemId: string): string | undefined {
  return Object.keys(containers).find((k) => containers[k].includes(itemId));
}

export function moveItemTo(tree: Tree, itemId: string, nodeId: string, index?: number): Tree {
  const c = containersOf(tree);
  const from = findNodeOfItem(c, itemId);
  if (!from) return tree;
  c[from] = c[from].filter((i) => i !== itemId);
  const target = c[nodeId].slice();
  target.splice(index ?? target.length, 0, itemId);
  c[nodeId] = target;
  return withContainers(tree, c);
}

export function shiftItem(tree: Tree, itemId: string, delta: number): Tree {
  const c = containersOf(tree);
  const node = findNodeOfItem(c, itemId);
  if (!node) return tree;
  const list = c[node].slice();
  const i = list.indexOf(itemId);
  const j = i + delta;
  if (j < 0 || j >= list.length) return tree;
  [list[i], list[j]] = [list[j], list[i]];
  c[node] = list;
  return withContainers(tree, c);
}

export function shiftNode(tree: Tree, nodeId: string, delta: number): Tree {
  const swap = <T extends { id: string }>(list: T[]): T[] => {
    const i = list.findIndex((n) => n.id === nodeId);
    const j = i + delta;
    if (i < 0 || j < 0 || j >= list.length) return list;
    const copy = list.slice();
    [copy[i], copy[j]] = [copy[j], copy[i]];
    return copy;
  };
  return {
    ...tree,
    sections: swap(tree.sections).map((s) => ({ ...s, subsections: swap(s.subsections ?? []) })),
  };
}

/** Question numbers follow student order: a section's direct questions, then its subsections. */
export function numberItems(tree: Tree): Record<string, number> {
  const out: Record<string, number> = {};
  let n = 0;
  for (const s of tree.sections) {
    for (const i of s.items) out[i.item_id] = ++n;
    for (const c of s.subsections ?? []) for (const i of c.items) out[i.item_id] = ++n;
  }
  return out;
}

export function replaceQuestion(tree: Tree, q: Question): Tree {
  const patch = (n: TreeNode): TreeNode => ({
    ...n,
    items: n.items.map((i) =>
      i.question.id === q.id
        ? { ...i, question: { ...i.question, ...q, snippet: (q.content_md ?? '').slice(0, 160) } }
        : i,
    ),
  });
  return { ...tree, sections: tree.sections.map((s) => ({ ...patch(s), subsections: (s.subsections ?? []).map(patch) })) };
}

export function itemOfQuestion(tree: Tree, questionId: string | null): TreeItem | undefined {
  if (!questionId) return undefined;
  return Object.values(itemsById(tree)).find((i) => i.question.id === questionId);
}

export function nodePath(tree: Tree, nodeId: string): string {
  for (const s of tree.sections) {
    if (s.id === nodeId) return s.title || 'Untitled section';
    const c = (s.subsections ?? []).find((x) => x.id === nodeId);
    if (c) return `${s.title || 'Section'} › ${c.title || 'Untitled'}`;
  }
  return '';
}

// --- Passage groups ---------------------------------------------------------------------
// Questions that share a passage must stay next to each other inside one node (the server
// reports `group_not_contiguous` / `group_split` otherwise). Every move goes through
// `repairGroups`, which keeps them together and says what it did.

export interface GroupRepair {
  containers: Record<string, string[]>;
  notes: string[];
}

const groupOf = (byId: Record<string, TreeItem>, id: string) => byId[id]?.question.group_id ?? null;

/** Sequence of item ids in student order (section questions, then each subsection). */
export function orderOf(tree: Tree): string[] {
  return allNodes(tree).flatMap((n) => n.items.map((i) => i.item_id));
}

export function repairGroups(original: Tree, containers: Record<string, string[]>, movedId: string): GroupRepair {
  const byId = itemsById(original);
  const next: Record<string, string[]> = Object.fromEntries(Object.entries(containers).map(([k, v]) => [k, v.slice()]));
  const node = findNodeOfItem(next, movedId);
  if (!node) return { containers, notes: [] };
  const gid = groupOf(byId, movedId);
  const notes: string[] = [];

  if (gid) {
    const members = orderOf(original).filter((id) => groupOf(byId, id) === gid);
    const list = next[node];
    const positions = members.map((m) => list.indexOf(m));
    const together = positions.every((p) => p >= 0) && Math.max(...positions) - Math.min(...positions) === members.length - 1;
    if (members.length > 1 && !together) {
      for (const k of Object.keys(next)) next[k] = next[k].filter((id) => id === movedId || !members.includes(id));
      const at = next[node].indexOf(movedId);
      next[node].splice(at, 1, ...members);
      notes.push(`The ${members.length} questions of this passage move together and stay next to each other.`);
    }
    return { containers: next, notes };
  }

  // A standalone question dropped into the middle of a passage goes to the nearer end of it.
  const list = next[node];
  const at = list.indexOf(movedId);
  const left = at > 0 ? groupOf(byId, list[at - 1]) : null;
  const right = at < list.length - 1 ? groupOf(byId, list[at + 1]) : null;
  if (left && left === right) {
    const members = list.filter((id) => groupOf(byId, id) === left);
    const origin = containersOf(original);
    const wasBefore = origin[node] ? origin[node].indexOf(movedId) !== -1 && origin[node].indexOf(movedId) < origin[node].indexOf(members[0]) : false;
    list.splice(at, 1);
    const first = list.indexOf(members[0]);
    const last = list.indexOf(members[members.length - 1]);
    list.splice(wasBefore ? last + 1 : first, 0, movedId);
    notes.push('A passage cannot be split, so the question was placed beside it instead of inside it.');
  }
  return { containers: next, notes };
}

/** Item ids that must travel with `ids` (the rest of their passage groups). */
export function withGroupMembers(tree: Tree, ids: string[]): { ids: string[]; added: number } {
  const byId = itemsById(tree);
  const groups = new Set(ids.map((i) => groupOf(byId, i)).filter(Boolean));
  const all = orderOf(tree).filter((i) => ids.includes(i) || (groups.size > 0 && groups.has(groupOf(byId, i))));
  return { ids: all, added: all.length - ids.length };
}

/** Passage groups that are currently split (not adjacent in one node). */
export function splitGroups(tree: Tree): string[] {
  const out: string[] = [];
  const byGroup: Record<string, { node: string; index: number }[]> = {};
  for (const n of allNodes(tree)) n.items.forEach((i, index) => {
    const g = i.question.group_id;
    if (g) (byGroup[g] ??= []).push({ node: n.id, index });
  });
  for (const [g, spots] of Object.entries(byGroup)) {
    if (spots.length < 2) continue;
    const sameNode = spots.every((s) => s.node === spots[0].node);
    const idx = spots.map((s) => s.index);
    if (!sameNode || Math.max(...idx) - Math.min(...idx) !== spots.length - 1) out.push(g);
  }
  return out;
}

/** Items in visible order, skipping collapsed nodes - the basis for shift-range selection. */
export function visibleOrder(tree: Tree, collapsed: Set<string>): string[] {
  const out: string[] = [];
  for (const s of tree.sections) {
    if (collapsed.has(s.id)) continue;
    out.push(...s.items.map((i) => i.item_id));
    for (const c of s.subsections ?? []) if (!collapsed.has(c.id)) out.push(...c.items.map((i) => i.item_id));
  }
  return out;
}

export function rangeBetween(order: string[], a: string, b: string): string[] {
  const i = order.indexOf(a);
  const j = order.indexOf(b);
  if (i < 0 || j < 0) return [b];
  return order.slice(Math.min(i, j), Math.max(i, j) + 1);
}
