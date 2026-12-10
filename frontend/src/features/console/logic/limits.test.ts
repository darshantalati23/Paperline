import { describe, expect, it } from 'vitest';
import type { Paper, PaperQuestion } from '@/lib/types';
import { blockedExplanation, blockingLimit, formatMarks, limitText, markValue, nodeKeys, nodeLimits, summariseChoiceSections } from './limits';

function q(key: string, section: string, sub: string | null, max = '4'): PaperQuestion {
  return { key, number: 1, type: 'mcq', content_md: '', definition: {}, marking_summary: '', max_score: max, group_id: null, section_id: section, subsection_id: sub };
}

const paper = {
  sections: [
    {
      id: 's1', title: 'Part A', instructions_md: '', question_keys: ['a1', 'a2'],
      policy: { response_limit: { count: 3, mode: 'limit', answered: 0 } },
      subsections: [{ id: 'sub1', title: 'Numerical', instructions_md: '', question_keys: ['a3'], policy: { response_limit: { count: 1, mode: 'limit', answered: 0 } } }],
    },
    {
      id: 's2', title: 'Part B', instructions_md: '', question_keys: ['b1', 'b2', 'b3'], subsections: [],
      choice: true, policy: { response_limit: { count: 2, mode: 'best_of', answered: 0 } },
    },
  ],
  sequence: ['a1', 'a2', 'a3', 'b1', 'b2', 'b3'],
  questions: {
    a1: q('a1', 's1', null), a2: q('a2', 's1', null), a3: q('a3', 's1', 'sub1'),
    b1: q('b1', 's2', null, '4'), b2: q('b2', 's2', null, '2'), b3: q('b3', 's2', null, '1/2'),
  },
  groups: {},
} as unknown as Paper;

describe('response limits', () => {
  it('a section counts its subsections too', () => {
    expect(nodeKeys(paper, 's1')).toEqual(['a1', 'a2', 'a3']);
    expect(nodeKeys(paper, 'sub1')).toEqual(['a3']);
  });

  it('counts local answers per node', () => {
    const answered = new Set(['a1', 'a3']);
    const limits = nodeLimits({ paper }, (k) => answered.has(k));
    expect(limits.find((l) => l.nodeId === 's1')).toMatchObject({ count: 3, answered: 2, mode: 'limit' });
    expect(limits.find((l) => l.nodeId === 'sub1')).toMatchObject({ count: 1, answered: 1 });
    expect(limits.find((l) => l.nodeId === 's2')).toMatchObject({ count: 2, mode: 'best_of', answered: 0 });
  });

  it('blocks an unanswered question once the node is full, but never a question already answered', () => {
    const answered = new Set(['a1', 'a2', 'a3']);
    const limits = nodeLimits({ paper }, (k) => answered.has(k));
    const a4 = q('a4', 's1', null);
    // a4 is not in the node's keys: only questions of the node are affected
    expect(blockingLimit(limits, a4, false)).toBeNull();
    const withKey = limits.map((l) => (l.nodeId === 's1' ? { ...l, keys: [...l.keys, 'a4'] } : l));
    expect(blockingLimit(withKey, a4, false)?.nodeId).toBe('s1');
    expect(blockingLimit(withKey, a4, true)).toBeNull();
    expect(blockingLimit(limits, paper.questions.a1, true)).toBeNull();
  });

  it('subsection limit blocks inside the subsection only', () => {
    const answered = new Set(['a3']);
    const limits = nodeLimits({ paper }, (k) => answered.has(k));
    // a3 itself is answered, so not blocked; nothing else is in sub1.
    expect(blockingLimit(limits, paper.questions.a3, true)).toBeNull();
    expect(blockingLimit(limits, paper.questions.a1, false)).toBeNull();
  });

  it('best_of never blocks', () => {
    const answered = new Set(['b1', 'b2', 'b3']);
    const limits = nodeLimits({ paper }, (k) => answered.has(k));
    expect(blockingLimit(limits, paper.questions.b1, false)).toBeNull();
  });

  it('wording', () => {
    expect(limitText({ count: 5, mode: 'limit', answered: 3 }, 'this section')).toBe('Answered 3 of at most 5 in this section');
    expect(limitText({ count: 5, mode: 'best_of', answered: 7 }, 'this section')).toBe('Best 5 answers count in this section (7 answered)');
    const l = nodeLimits({ paper }, () => true).find((x) => x.nodeId === 's1')!;
    expect(blockedExplanation(l)).toContain('Part A');
  });

  it('falls back to the top-level response_limits list', () => {
    const bare = { ...paper, sections: paper.sections.map((s) => ({ ...s, policy: undefined, subsections: s.subsections.map((x) => ({ ...x, policy: undefined })) })) } as Paper;
    const limits = nodeLimits({ paper: bare, response_limits: [{ node_id: 's1', count: 2, mode: 'limit', answered: 0 }] }, () => false);
    expect(limits).toHaveLength(1);
    expect(limits[0]).toMatchObject({ nodeId: 's1', title: 'Part A', count: 2 });
  });
});

describe('choice section summaries', () => {
  it('counts questions and sums marks, capping at a best-of/limit count', () => {
    const [b] = summariseChoiceSections(paper, [{ id: 's2', title: 'Part B' }]);
    expect(b.questions).toBe(3);
    expect(b.marks).toBe('6'); // best 2 of 4, 2, 1/2
  });
  it('parses fractions and decimals', () => {
    expect(markValue('4')).toBe(4);
    expect(markValue('-1/3')).toBeCloseTo(-0.3333, 3);
    expect(markValue('2.5')).toBe(2.5);
    expect(markValue(undefined)).toBe(0);
    expect(formatMarks(7 / 3)).toBe('2.33');
  });
});
