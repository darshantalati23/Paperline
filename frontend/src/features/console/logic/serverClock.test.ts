import { describe, expect, it } from 'vitest';
import { ServerClock } from './serverClock';

function makeClock(start = 0) {
  let t = start;
  const clock = new ServerClock(() => t);
  return { clock, advance: (ms: number) => (t += ms), set: (v: number) => (t = v) };
}

describe('ServerClock', () => {
  it('uses the midpoint of the request as the sync instant', () => {
    const { clock, set } = makeClock(1000);
    // Request ran 1000..1400 on the perf timeline; server said 10:00:00.000.
    clock.sync('2026-01-01T10:00:00.000Z', 1000, 1400);
    set(1400); // response received -> 200 ms after the midpoint
    expect(clock.now()).toBe(Date.parse('2026-01-01T10:00:00.200Z'));
  });

  it('extrapolates only from the monotonic timer, not Date.now()', () => {
    const { clock, advance } = makeClock(0);
    clock.sync('2026-01-01T10:00:00Z', 0, 0);
    advance(60_000);
    expect(clock.nowIso()).toBe('2026-01-01T10:01:00.000Z');
  });

  it('computes time until a deadline', () => {
    const { clock, advance } = makeClock(0);
    clock.sync('2026-01-01T10:00:00Z', 0, 0);
    expect(clock.msUntil('2026-01-01T10:00:30Z')).toBe(30_000);
    advance(31_000);
    expect(clock.msUntil('2026-01-01T10:00:30Z')).toBe(-1000);
    expect(clock.msUntil(null)).toBe(Infinity);
  });

  it('ignores a wildly slow sample but accepts a normal one', () => {
    const { clock, set } = makeClock(0);
    clock.sync('2026-01-01T10:00:00Z', 0, 40); // rtt 40, mid 20
    set(1000);
    clock.sync('2026-01-01T10:00:09.000Z', 1000, 9000); // rtt 8000: garbage latency
    set(1020);
    // still based on the first sample: 10:00:00 at perf 20 -> 1000 ms later
    expect(clock.now()).toBe(Date.parse('2026-01-01T10:00:01.000Z'));
    clock.sync('2026-01-01T10:00:01.020Z', 1000, 1040); // normal sample, mid 1020
    expect(clock.now()).toBe(Date.parse('2026-01-01T10:00:01.020Z'));
  });

  it('ignores an unparsable timestamp', () => {
    const { clock } = makeClock(0);
    clock.sync('nonsense', 0, 10);
    expect(clock.isSynced).toBe(false);
  });
});
