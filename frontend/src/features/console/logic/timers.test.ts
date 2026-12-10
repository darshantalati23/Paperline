import { describe, expect, it } from 'vitest';
import { freezeTimer, startTimer, timerLeftMs, timersFromState } from './timers';

const info = (remaining: number, expired = false) => ({ limit_seconds: 30, used_seconds: 30 - remaining, remaining_seconds: remaining, expired });

describe('question timers', () => {
  it('the open question counts down from the server instant; others stand still', () => {
    const map = timersFromState({ q1: info(20), q2: info(30) }, 'q1', 'q1', 1_000_000, 1_000_500);
    expect(timerLeftMs(map, 'q1', 1_000_000)).toBe(20_000);
    expect(timerLeftMs(map, 'q1', 1_005_000)).toBe(15_000);
    expect(timerLeftMs(map, 'q2', 1_005_000)).toBe(30_000);
    expect(timerLeftMs(map, 'q3', 1_005_000)).toBeNull();
    expect(timerLeftMs(map, null, 0)).toBeNull();
  });

  it('a question entered locally starts counting from now', () => {
    const map = timersFromState({ q1: info(30) }, 'q1', 'other', 1_000_000, 1_002_000);
    expect(timerLeftMs(map, 'q1', 1_002_000)).toBe(30_000);
    expect(timerLeftMs(map, 'q1', 1_012_000)).toBe(20_000);
  });

  it('reaches zero and stays expired', () => {
    const map = timersFromState({ q1: info(3) }, 'q1', 'q1', 0, 0);
    expect(timerLeftMs(map, 'q1', 3_000)).toBe(0);
    expect(timerLeftMs(map, 'q1', 99_000)).toBe(0);
    expect(timersFromState({ q1: info(0, true) }, 'q1', 'q1', 0, 0).q1.expired).toBe(true);
  });

  it('leaving freezes the remaining time, returning resumes it', () => {
    const map = timersFromState({ q1: info(30), q2: info(30) }, 'q1', 'q1', 0, 0);
    freezeTimer(map, 'q1', 10_000); // left after 10 s
    startTimer(map, 'q2', 10_000);
    expect(timerLeftMs(map, 'q1', 50_000)).toBe(20_000);
    expect(timerLeftMs(map, 'q2', 15_000)).toBe(25_000);
    startTimer(map, 'q1', 60_000);
    expect(timerLeftMs(map, 'q1', 65_000)).toBe(15_000);
  });

  it('an expired timer is never restarted', () => {
    const map = timersFromState({ q1: info(0, true) }, null, null, 0, 0);
    startTimer(map, 'q1', 5);
    expect(timerLeftMs(map, 'q1', 100)).toBe(0);
  });
});
