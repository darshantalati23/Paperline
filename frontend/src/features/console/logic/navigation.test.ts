import { describe, expect, it } from 'vitest';
import type { Paper } from '@/lib/types';
import { activeSection, canOpen, nextTarget, previousTarget, type NavContext } from './navigation';

function paper(): Paper {
  const mk = (key: string, n: number, section_id: string) => ({
    key, number: n, type: 'mcq' as const, content_md: '', definition: {}, marking_summary: '', max_score: '1',
    group_id: null, section_id, subsection_id: null,
  });
  return {
    sections: [
      { id: 's1', title: 'A', instructions_md: '', question_keys: ['a', 'b'], subsections: [], state: 'active' },
      { id: 's2', title: 'B', instructions_md: '', question_keys: ['c'], subsections: [], state: 'upcoming' },
    ],
    sequence: ['a', 'b', 'c'],
    questions: { a: mk('a', 1, 's1'), b: mk('b', 2, 's1'), c: mk('c', 3, 's2') },
    groups: {},
  };
}
const ctx = (over: Partial<NavContext> = {}): NavContext => ({
  paper: paper(), accessible: new Set(['a', 'b']), mode: 'free', sectional: false, furthestIndex: 0, ...over,
});

describe('navigation rules', () => {
  it('moves to the next question inside the section', () => {
    expect(nextTarget(ctx(), 'a')).toEqual({ type: 'question', key: 'b' });
  });
  it('asks to finish the section when later sections are released one at a time', () => {
    expect(nextTarget(ctx({ mode: 'sequential_sections' }), 'b')).toEqual({ type: 'finish-section', sectionId: 's1' });
    expect(nextTarget(ctx({ sectional: true }), 'b')).toEqual({ type: 'finish-section', sectionId: 's1' });
  });
  it('crosses sections in free mode when the next one is open, else stops', () => {
    expect(nextTarget(ctx({ accessible: new Set(['a', 'b', 'c']) }), 'b')).toEqual({ type: 'question', key: 'c' });
    expect(nextTarget(ctx(), 'b')).toEqual({ type: 'end' });
    expect(nextTarget(ctx({ accessible: new Set(['a', 'b', 'c']) }), 'c')).toEqual({ type: 'end' });
  });
  it('forward-only forbids Back and earlier palette entries', () => {
    const c = ctx({ mode: 'forward_only', furthestIndex: 1 });
    expect(previousTarget(c, 'b')).toBeNull();
    expect(canOpen(c, 'a')).toBe(false);
    expect(canOpen(c, 'b')).toBe(true);
  });
  it('free mode Back stops at the first accessible question', () => {
    expect(previousTarget(ctx(), 'b')).toBe('a');
    expect(previousTarget(ctx(), 'a')).toBeNull();
  });
  it('finds the active section', () => {
    expect(activeSection(paper())?.id).toBe('s1');
  });
});
