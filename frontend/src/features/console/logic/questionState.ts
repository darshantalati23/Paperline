/**
 * Palette state derivation.
 *
 * A question's state is derived from independent facts rather than stored,
 * so e.g. "answered" and "marked for review" can both be true without a
 * combinatorial state machine:
 *
 *   visited | answered | marked  ->  state
 *   --------+----------+--------+----------------
 *   no      | no       | no     |  not_visited
 *   *       | no       | no     |  not_answered   (visited, nothing saved)
 *   *       | yes      | no     |  answered
 *   *       | no       | yes    |  marked
 *   *       | yes      | yes    |  answered_marked (evaluated normally)
 *
 * Marking or answering implies the question has been seen, so those win
 * over a stale `visited=false`.
 */
import type { ResponsePayload } from '@/lib/types';
import type { QuestionStateName } from '../types';

export function isAnswered(payload: ResponsePayload): boolean {
  return payload !== null && payload !== undefined;
}

export function deriveQuestionState(f: { visited: boolean; payload: ResponsePayload; marked: boolean }): QuestionStateName {
  const answered = isAnswered(f.payload);
  if (answered && f.marked) return 'answered_marked';
  if (f.marked) return 'marked';
  if (answered) return 'answered';
  return f.visited ? 'not_answered' : 'not_visited';
}

export const STATE_LABELS: Record<QuestionStateName, string> = {
  not_visited: 'not visited',
  not_answered: 'not answered',
  answered: 'answered',
  marked: 'marked for review',
  answered_marked: 'answered, marked for review',
};

export function emptyCounts(): Record<QuestionStateName, number> {
  return { not_visited: 0, not_answered: 0, answered: 0, marked: 0, answered_marked: 0 };
}

/** Accessible name for a palette button, e.g. "Question 7: answered, marked for review". */
export function paletteLabel(number: number, state: QuestionStateName, extra: { current?: boolean; locked?: boolean; unsynced?: boolean; unavailable?: boolean; viewOnly?: boolean }): string {
  const parts = [`Question ${number}: ${STATE_LABELS[state]}`];
  if (extra.locked) parts.push('locked');
  if (extra.viewOnly) parts.push('view-only');
  if (extra.unavailable) parts.push('not available');
  if (extra.unsynced) parts.push('not yet saved to the server');
  if (extra.current) parts.push('current question');
  return parts.join(', ');
}

/** Count palette states over a list of question keys. */
export function countStates(
  keys: readonly string[],
  stateOf: (key: string) => QuestionStateName,
): Record<QuestionStateName, number> {
  const counts = emptyCounts();
  for (const k of keys) counts[stateOf(k)]++;
  return counts;
}
