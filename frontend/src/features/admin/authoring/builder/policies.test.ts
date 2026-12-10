import { describe, expect, it } from 'vitest';
import { checkNodeForm, policyChips, settingsErrors, toNodeForm, toSettings } from './policies';

describe('node policies', () => {
  it('round-trips only the overridden keys', () => {
    const raw = { shuffle: false, navigation: 'sequential', question_timer_seconds: 0, response_limit: { count: 5, mode: 'best_of' }, pool: { draw: 10 } };
    expect(toSettings(toNodeForm(raw))).toEqual(raw);
    expect(toSettings(toNodeForm({}))).toEqual({});
  });
  it('folds the legacy questions flag into shuffle', () => {
    expect(toSettings(toNodeForm({ questions: false }))).toEqual({ shuffle: false });
  });
  it('validates ranges before saving', () => {
    const f = toNodeForm({});
    expect(checkNodeForm({ ...f, timer: 'set', timerSeconds: '2' }).question_timer_seconds).toBeTruthy();
    expect(checkNodeForm({ ...f, poolOn: true, poolDraw: '' }).pool).toBeTruthy();
    expect(checkNodeForm({ ...f, limitOn: true, limitCount: '5' })).toEqual({});
  });
  it('maps pydantic errors to fields', () => {
    const e = settingsErrors({ settings: [{ loc: ['pool', 'draw'], msg: 'Input should be greater than or equal to 1' }, { loc: ['bogus'], msg: 'Extra inputs are not permitted' }] });
    expect(e.pool).toMatch(/greater/);
    expect(e.general).toMatch(/Extra/);
  });
  it('produces compact chips', () => {
    expect(policyChips({ pool: { draw: 3 }, response_limit: { count: 2, mode: 'limit' } }).map((c) => c.text)).toEqual(['answer ≤ 2', 'pool 3']);
  });
});
