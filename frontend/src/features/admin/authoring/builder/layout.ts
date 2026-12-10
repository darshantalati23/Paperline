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
