/**
 * Pure navigation rules for the console: what "Next"/"Back" mean and which
 * palette entries may be opened. The server enforces the same rules on every
 * write; this module only decides what to offer and where to go.
 */
import type { NavigationMode, Paper, PaperSection, SectionState } from '@/lib/types';

export interface NavContext {
  paper: Paper;
  accessible: ReadonlySet<string>;
  mode: NavigationMode;
  /** Sections are released one window at a time. */
  sectional: boolean;
  furthestIndex: number;
}

export type NextTarget =
  | { type: 'question'; key: string }
  /** Last question of a section that must be finished explicitly before moving on. */
  | { type: 'finish-section'; sectionId: string }
  | { type: 'end' };

export function sectionState(s: PaperSection): SectionState {
  return s.state ?? 'active';
}

export function sectionKeys(paper: Paper, sectionId: string): string[] {
  return paper.sequence.filter((k) => paper.questions[k]?.section_id === sectionId);
}

/** May the student open this question right now? */
export function canOpen(ctx: NavContext, key: string): boolean {
  if (!ctx.accessible.has(key)) return false;
  if (ctx.mode === 'forward_only') return ctx.paper.sequence.indexOf(key) >= ctx.furthestIndex;
  return true;
}

export function nextTarget(ctx: NavContext, from: string): NextTarget {
  const { paper } = ctx;
  const q = paper.questions[from];
  const i = paper.sequence.indexOf(from);
  // Withheld (not yet released) sections have no question bodies: ignore their keys.
  const after = paper.sequence.slice(i + 1).filter((k) => paper.questions[k]);
  const inSection = after.find((k) => paper.questions[k].section_id === q.section_id && canOpen(ctx, k));
  if (inSection) return { type: 'question', key: inSection };

  const laterExists = after.some((k) => paper.questions[k].section_id !== q.section_id);
  if (!laterExists) return { type: 'end' };

  const sectionsReleasedOneByOne = ctx.mode === 'sequential_sections' || ctx.sectional;
  if (sectionsReleasedOneByOne) return { type: 'finish-section', sectionId: q.section_id };

  const anyOpen = after.find((k) => canOpen(ctx, k));
  return anyOpen ? { type: 'question', key: anyOpen } : { type: 'end' };
}

export function previousTarget(ctx: NavContext, from: string): string | null {
  if (ctx.mode === 'forward_only') return null;
  const i = ctx.paper.sequence.indexOf(from);
  for (let j = i - 1; j >= 0; j--) {
    const k = ctx.paper.sequence[j];
    if (canOpen(ctx, k)) return k;
  }
  return null;
}

export function firstOpenInSection(ctx: NavContext, sectionId: string): string | null {
  return sectionKeys(ctx.paper, sectionId).find((k) => canOpen(ctx, k)) ?? null;
}

/** The section the student is currently allowed to work in (null while waiting between windows). */
export function activeSection(paper: Paper): PaperSection | null {
  return paper.sections.find((s) => sectionState(s) === 'active') ?? null;
}
