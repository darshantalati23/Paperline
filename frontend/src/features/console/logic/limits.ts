/**
 * Response limits ("answer at most K questions in this section") and optional
 * section choice, as pure functions over the paper. The server enforces both
 * (409 response_limit_reached / 403 section_not_selected); this module decides
 * what the console offers and explains.
 */
import type { Paper, PaperQuestion, PaperSection } from '@/lib/types';
import type { ConsoleView, NodePolicyBlock } from '../types';

export interface NodeLimit {
  nodeId: string;
  title: string;
  count: number;
  mode: 'limit' | 'best_of';
  /** Questions currently answered in the node (local state: includes edits not yet confirmed). */
  answered: number;
  /** Keys of every question counted by the node (a section counts its subsections too). */
  keys: string[];
}

type WithPolicy = { policy?: NodePolicyBlock };

/** Keys counted by a node: a section includes its subsections' questions. */
export function nodeKeys(paper: Paper, nodeId: string): string[] {
  for (const s of paper.sections) {
    if (s.id === nodeId) return [...s.question_keys, ...s.subsections.flatMap((x) => x.question_keys)];
    const sub = s.subsections.find((x) => x.id === nodeId);
    if (sub) return [...sub.question_keys];
  }
  return [];
}

/** Every node that has a response limit, with its live "answered" count. */
export function nodeLimits(
  view: Pick<ConsoleView, 'paper' | 'response_limits'>,
  isAnswered: (key: string) => boolean,
): NodeLimit[] {
  const found = new Map<string, { title: string; count: number; mode: 'limit' | 'best_of' }>();
  for (const s of view.paper.sections) {
    const own = (s as PaperSection & WithPolicy).policy?.response_limit;
    if (own) found.set(s.id, { title: s.title, count: own.count, mode: own.mode });
    for (const sub of s.subsections) {
      const subOwn = (sub as WithPolicy).policy?.response_limit;
      if (subOwn) found.set(sub.id, { title: sub.title, count: subOwn.count, mode: subOwn.mode });
    }
  }
  for (const l of view.response_limits ?? []) {
    if (!found.has(l.node_id)) {
      const title = view.paper.sections.find((s) => s.id === l.node_id)?.title ?? view.paper.sections.flatMap((s) => s.subsections).find((x) => x.id === l.node_id)?.title ?? 'this part';
      found.set(l.node_id, { title, count: l.count, mode: l.mode });
    }
  }
  return [...found.entries()].map(([nodeId, v]) => {
    const keys = nodeKeys(view.paper, nodeId);
    return { nodeId, ...v, keys, answered: keys.filter(isAnswered).length };
  });
}

/** Limits that apply to one question (its subsection and its section). */
export function limitsForQuestion(limits: NodeLimit[], q: PaperQuestion): NodeLimit[] {
  return limits.filter((l) => l.keys.includes(q.key));
}

/**
 * The limit that currently prevents answering `q`, or null. Only `limit` mode blocks; a question that
 * already has an answer may still be changed or cleared (clearing frees a slot).
 */
export function blockingLimit(limits: NodeLimit[], q: PaperQuestion, answeredHere: boolean): NodeLimit | null {
  if (answeredHere) return null;
  return limitsForQuestion(limits, q).find((l) => l.mode === 'limit' && l.answered >= l.count) ?? null;
}

export function limitText(l: Pick<NodeLimit, 'count' | 'mode' | 'answered'>, scope = 'this part'): string {
  return l.mode === 'best_of'
    ? `Best ${l.count} answers count in ${scope} (${l.answered} answered)`
    : `Answered ${l.answered} of at most ${l.count} in ${scope}`;
}

export function blockedExplanation(l: NodeLimit): string {
  return `You have already answered ${l.count} ${l.count === 1 ? 'question' : 'questions'} in ${l.title}, which is the most that may be answered. Clear one of your answers there to answer this question instead.`;
}

// --- section choice ------------------------------------------------------------------

/** Parse "4", "-1/3", "2.5" into a number (display purposes only; marks stay exact on the server). */
export function markValue(s: string | undefined | null): number {
  if (!s) return 0;
  const frac = /^(-?\d+(?:\.\d+)?)\/(\d+(?:\.\d+)?)$/.exec(s.trim());
  if (frac) return Number(frac[1]) / Number(frac[2]);
  const n = Number(s);
  return Number.isFinite(n) ? n : 0;
}

export function formatMarks(n: number): string {
  return String(parseFloat(n.toFixed(2)));
}

export interface ChoiceSectionSummary {
  id: string;
  title: string;
  questions: number;
  marks: string;
}

/** Question count and maximum marks of each choice section (a limit caps the marks at its best `count`). */
export function summariseChoiceSections(paper: Paper, ids: Array<{ id: string; title: string }>): ChoiceSectionSummary[] {
  return ids.map(({ id, title }) => {
    const sec = paper.sections.find((s) => s.id === id);
    const keys = sec ? nodeKeys(paper, id) : [];
    const maxima = keys.map((k) => markValue(paper.questions[k]?.max_score)).sort((a, b) => b - a);
    const limit = (sec as (PaperSection & WithPolicy) | undefined)?.policy?.response_limit;
    const counted = limit ? maxima.slice(0, limit.count) : maxima;
    return { id, title: sec?.title ?? title, questions: keys.length, marks: formatMarks(counted.reduce((a, b) => a + b, 0)) };
  });
}

/** The effective node policy of a question's subsection (else its section). */
export function questionPolicy(paper: Paper, q: PaperQuestion): NodePolicyBlock | undefined {
  const sec = paper.sections.find((s) => s.id === q.section_id) as (PaperSection & WithPolicy) | undefined;
  const sub = sec?.subsections.find((x) => x.id === q.subsection_id) as (WithPolicy & { id: string }) | undefined;
  return sub?.policy ?? sec?.policy;
}
