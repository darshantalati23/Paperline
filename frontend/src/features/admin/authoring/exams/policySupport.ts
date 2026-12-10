/** Defaults and parsing for the V2 exam policies (attempts, sections, milestones, choice, fullscreen). */
import type { ExamPolicies, TimingMode, Tree } from '../types';

export const DEFAULT_ATTEMPTS = { max_attempts: 1 as number | null, ranking: 'first' as const, cooldown_minutes: 0 };
export const DEFAULT_SECTIONS = { early_finish: true, unused_time: 'forfeit' as const };

export type AttemptMode = 'one' | 'limited' | 'unlimited';
export const attemptMode = (max: number | null | undefined): AttemptMode => (max === null ? 'unlimited' : max === undefined || max === 1 ? 'one' : 'limited');

/** "30, 10, 5" -> [30, 10, 5]; `error` explains what the server would refuse. */
export function parseMilestones(text: string): { value: number[]; error: string | null } {
  const parts = text.split(/[,\s]+/).filter(Boolean);
  const nums = parts.map(Number);
  if (nums.some((n) => !Number.isInteger(n) || n < 1 || n > 600)) return { value: [], error: 'Use whole minutes from 1 to 600, separated by commas.' };
  if (new Set(nums).size !== nums.length) return { value: [], error: 'Each milestone must be different.' };
  if (nums.length > 10) return { value: [], error: 'At most 10 milestones.' };
  return { value: [...nums].sort((a, b) => b - a), error: null };
}

/** Ids of the top-level sections that still exist (stale ids would be rejected by the server). */
export function liveChoice(policies: ExamPolicies, tree: Tree | null): ExamPolicies['section_choice'] {
  const c = policies.section_choice;
  if (!c || !tree) return c ?? null;
  const ids = new Set(tree.sections.map((s) => s.id));
  return { ...c, section_ids: c.section_ids.filter((id) => ids.has(id)) };
}

/** Why carry-forward is unavailable, or null when it can be chosen. */
export function carryForwardBlocked(mode: TimingMode, sectional: boolean): string | null {
  if (!sectional) return 'Needs sectional timing: only sections with their own windows have time to carry over.';
  if (mode === 'global') return 'Not available with a synchronised start: every window is fixed for everyone. Use individual countdown instead.';
  if (mode === 'window' || mode === 'untimed') return 'Only available with individual countdown, where each student has their own section windows.';
  return null;
}
