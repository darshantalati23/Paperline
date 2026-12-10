/**
 * Per-question countdowns. The server accumulates time between navigate
 * enter/exit; the console only extrapolates the *running* question locally and
 * re-reads the truth whenever the state is refetched.
 */
import type { QuestionTimerInfo } from '../types';

export interface LocalTimer {
  limitMs: number;
  /** Time left at `anchorMs`. */
  remainingMs: number;
  /** Server-clock instant at which `remainingMs` was true while the question was open; null when not running. */
  anchorMs: number | null;
  expired: boolean;
}

export type TimerMap = Record<string, LocalTimer>;

/**
 * Build the local timers from a state payload. `currentKey` is the question the student is on;
 * when it is also the question the server has open, the server's `used_seconds` already includes
 * the running interval up to `serverNowMs`, otherwise the interval starts when we navigate.
 */
export function timersFromState(
  timers: Record<string, QuestionTimerInfo> | undefined,
  currentKey: string | null,
  serverCurrent: string | null,
  serverNowMs: number,
  clockNowMs: number,
): TimerMap {
  const out: TimerMap = {};
  for (const [key, t] of Object.entries(timers ?? {})) {
    const remainingMs = Math.max(0, t.remaining_seconds * 1000);
    let anchorMs: number | null = null;
    if (key === currentKey) anchorMs = key === serverCurrent ? serverNowMs : clockNowMs;
    out[key] = { limitMs: t.limit_seconds * 1000, remainingMs, anchorMs, expired: t.expired || remainingMs <= 0 };
  }
  return out;
}

/** Milliseconds left on `key`'s timer at `nowMs`, or null when the question has no timer. */
export function timerLeftMs(map: TimerMap, key: string | null, nowMs: number): number | null {
  if (!key) return null;
  const t = map[key];
  if (!t) return null;
  if (t.expired) return 0;
  if (t.anchorMs === null) return t.remainingMs;
  return Math.max(0, t.remainingMs - Math.max(0, nowMs - t.anchorMs));
}

/** Stop the question's countdown (the student left it). */
export function freezeTimer(map: TimerMap, key: string | null, nowMs: number): void {
  if (!key || !map[key]) return;
  const left = timerLeftMs(map, key, nowMs) ?? 0;
  map[key] = { ...map[key], remainingMs: left, anchorMs: null, expired: map[key].expired || left <= 0 };
}

/** Start (or continue) the question's countdown. */
export function startTimer(map: TimerMap, key: string | null, nowMs: number): void {
  if (!key || !map[key] || map[key].expired) return;
  map[key] = { ...map[key], anchorMs: nowMs };
}
