import { describe, expect, it } from 'vitest';
import {
  countingAttempts,
  groupHistory,
  filterAvailable,
  matchesFilter,
  percent,
  seconds,
  tabAvailability,
  timelineBlocks,
  versusReference,
} from './derive';
import type { Flags, TimeStrategy } from '../analyticsTypes';

const ALL: Flags = { scores: true, breakdown: true, responses: true, answers: true, solutions: true, ranks: true, cohort: true };

describe('seconds', () => {
  it('keeps second precision for short spans', () => {
    expect(seconds(45)).toBe('45 s');
    expect(seconds(110)).toBe('1 min 50 s');
    expect(seconds(120)).toBe('2 min');
    expect(seconds(3725)).toBe('1 h 2 min');
    expect(seconds(null)).toBe('—');
  });
});

describe('percent', () => {
  it('drops trailing zeros and handles missing values', () => {
    expect(percent({ percent: '80' } as never)).toBe('80%');
    expect(percent({ percent: '85.71' } as never)).toBe('85.71%');
    expect(percent({ percent: '66.60' } as never)).toBe('66.6%');
    expect(percent(null)).toBe('—');
  });
});

describe('tabAvailability', () => {
  it('follows the release flags', () => {
    const t = tabAvailability({ ...ALL, breakdown: false, cohort: false, ranks: false, solutions: false, answers: false, responses: false });
    expect(t.overview.available).toBe(true);
    expect(t.time.available).toBe(false);
    expect(t.sections.available).toBe(false);
    expect(t.compare.available).toBe(false);
    expect(t.solutions.available).toBe(false);
    expect(tabAvailability({ ...ALL, cohort: false }).compare.available).toBe(true);
  });
});

describe('solution filters', () => {
  it('matches every filter from the analytics row', () => {
    const s = { classification: 'incorrect', negative: true, marked: true, bookmarked: false, revisited: true, timeIntensive: false };
    expect(matchesFilter(s, 'incorrect')).toBe(true);
    expect(matchesFilter(s, 'partial')).toBe(false);
    expect(matchesFilter(s, 'negative')).toBe(true);
    expect(matchesFilter(s, 'bookmarked')).toBe(false);
    expect(matchesFilter(s, 'revisited')).toBe(true);
    expect(matchesFilter(s, 'time_intensive')).toBe(false);
  });
  it('hides filters that cannot be computed', () => {
    expect(filterAvailable('revisited', false, true)).toBe(false);
    expect(filterAvailable('incorrect', false, true)).toBe(true);
    expect(filterAvailable('incorrect', false, false)).toBe(false);
  });
});

describe('versusReference', () => {
  it('compares without judging', () => {
    expect(versusReference(90, 45)).toBe('2.0x reference');
    expect(versusReference(40, 45)).toBe('close to reference');
    expect(versusReference(10, 45)).toBe('0.2x reference');
    expect(versusReference(10, null)).toBe('no reference');
  });
});

describe('countingAttempts', () => {
  const row = (id: string, n: number, total: string | null) => ({
    attempt_id: id,
    exam_id: 'e',
    status: 'submitted' as const,
    attempt_number: n,
    result_state: 'available' as const,
    score: total ? { total: { exact: total, display: total }, max: { exact: '10', display: '10' } } : null,
  });
  const rows = [row('a1', 1, '4'), row('a2', 2, '9'), row('a3', 3, '6')];
  it('first / latest', () => {
    expect([...countingAttempts(rows, new Map([['e', 'first']])).counting]).toEqual(['a1']);
    expect([...countingAttempts(rows, new Map([['e', 'latest']])).counting]).toEqual(['a3']);
  });
  it('highest picks the earlier attempt on ties and reports unknowns', () => {
    expect([...countingAttempts([row('a1', 1, '9'), row('a2', 2, '9')], new Map([['e', 'highest']])).counting]).toEqual(['a1']);
    expect([...countingAttempts(rows, new Map([['e', 'highest']])).counting]).toEqual(['a2']);
    const unknown = countingAttempts([row('a1', 1, '4'), row('a2', 2, null)], new Map([['e', 'highest']]));
    expect(unknown.counting.size).toBe(0);
    expect(unknown.undetermined.has('e')).toBe(true);
  });
});

describe('timelineBlocks', () => {
  it('positions visits as shares of elapsed time', () => {
    const ts = {
      totals: { elapsed_seconds: 200, paused_seconds: 0 },
      timeline: {
        visits: [
          { question_key: 'q1', section_id: 's', visit: 1, offset_seconds: 0, foreground_seconds: 50, viewing_seconds: 50, hidden_seconds: 0, offline_seconds: 0, overlay_seconds: 0 },
          { question_key: 'q2', section_id: 's', visit: 1, offset_seconds: 50, foreground_seconds: 150, viewing_seconds: 150, hidden_seconds: 0, offline_seconds: 0, overlay_seconds: 0 },
        ],
      },
    } as unknown as TimeStrategy;
    const b = timelineBlocks(ts, new Map([['q1', 1], ['q2', 2]]), ['s']);
    expect(b[0]).toMatchObject({ number: 1, leftPct: 0, widthPct: 25 });
    expect(b[1]).toMatchObject({ number: 2, leftPct: 25, widthPct: 75 });
  });
});

describe('groupHistory', () => {
  it('groups by exam, orders attempts and puts the newest exam first', () => {
    const at = (id: string, exam: string, n: number, when: string) =>
      ({ attempt_id: id, exam_id: exam, exam_title: exam, attempt_number: n, submitted_at: when, scores_released: true, score: null }) as never;
    const groups = groupHistory(
      [at('a2', 'A', 2, '2026-01-02T00:00:00Z'), at('a1', 'A', 1, '2026-01-01T00:00:00Z'), at('b1', 'B', 1, '2026-02-01T00:00:00Z')],
      [{ exam_id: 'A', exam_title: 'A', attempts: ['a2', 'a1'] }, { exam_id: 'B', exam_title: 'B', attempts: ['b1'] }],
    );
    expect(groups.map((g) => g.examId)).toEqual(['B', 'A']);
    expect(groups[1].rows.map((r) => r.attempt_id)).toEqual(['a1', 'a2']);
  });
});
