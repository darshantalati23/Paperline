import { describe, expect, it } from 'vitest';
import { deriveQuestionState, emptyCounts, paletteLabel } from './questionState';

describe('deriveQuestionState', () => {
  it('derives every state from independent properties', () => {
    expect(deriveQuestionState({ visited: false, payload: null, marked: false })).toBe('not_visited');
    expect(deriveQuestionState({ visited: true, payload: null, marked: false })).toBe('not_answered');
    expect(deriveQuestionState({ visited: true, payload: { selected: 'a' }, marked: false })).toBe('answered');
    expect(deriveQuestionState({ visited: true, payload: null, marked: true })).toBe('marked');
    expect(deriveQuestionState({ visited: true, payload: { value: false }, marked: true })).toBe('answered_marked');
  });
  it('treats a falsy-but-present payload (false, empty-ish objects) as answered', () => {
    expect(deriveQuestionState({ visited: true, payload: { value: false }, marked: false })).toBe('answered');
  });
  it('marking or answering overrides a stale visited=false', () => {
    expect(deriveQuestionState({ visited: false, payload: { selected: 'b' }, marked: false })).toBe('answered');
    expect(deriveQuestionState({ visited: false, payload: null, marked: true })).toBe('marked');
  });
  it('builds accessible labels', () => {
    expect(paletteLabel(7, 'answered_marked', {})).toBe('Question 7: answered, marked for review');
    expect(paletteLabel(2, 'not_answered', { current: true, unsynced: true })).toContain('not yet saved');
    expect(Object.values(emptyCounts()).every((n) => n === 0)).toBe(true);
  });
});
