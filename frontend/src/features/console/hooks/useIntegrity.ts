import { useEffect, useRef } from 'react';
import type { ConsoleApi } from '../api/consoleApi';
import type { ServerClock } from '../logic/serverClock';
import type { VisibilityPeriod, VisibilityResult } from '../types';

/**
 * Tab-switch monitoring based solely on the Page Visibility API.
 *
 * A "hidden period" starts when the page becomes hidden and is REPORTED only
 * when the page becomes visible again. A refresh or closing the tab therefore
 * never produces a report (the page never becomes visible again), as
 * required. Periods separated by less than `debounceMs` are merged into one
 * (alt-tabbing back and forth in a blink is a single switch). Each period has
 * a stable `period_id`, so retrying after a network failure cannot double-count.
 * Durations use performance.now(); timestamps use the server-synchronised clock.
 */
export function useIntegrity(opts: {
  api: ConsoleApi;
  clock: ServerClock;
  enabled: boolean;
  debounceMs: number;
  onResult: (r: VisibilityResult) => void;
}) {
  const { api, clock, enabled, debounceMs } = opts;
  const onResult = useRef(opts.onResult);
  useEffect(() => {
    onResult.current = opts.onResult;
  });

  useEffect(() => {
    if (!enabled) return;
    let hiddenPerf: number | null = null;
    let hiddenAtIso = '';
    let periodId = '';
    let mergeTimer: number | null = null;
    let pending: VisibilityPeriod | null = null;
    let pendingStartPerf = 0;
    let disposed = false;

    async function send(p: VisibilityPeriod, attempt = 0): Promise<void> {
      try {
        const r = await api.reportVisibility(p);
        if (r && !disposed) onResult.current(r);
      } catch (err) {
        const status = (err as { status?: number }).status ?? 0;
        // Retry transient failures with the SAME period_id (idempotent on the server).
        if ((status === 0 || status >= 500) && attempt < 8 && !disposed) {
          window.setTimeout(() => void send(p, attempt + 1), Math.min(30_000, 1500 * 2 ** attempt));
        }
      }
    }

    function commit() {
      mergeTimer = null;
      if (pending) {
        const p = pending;
        pending = null;
        void send(p);
      }
    }

    function onChange() {
      if (document.visibilityState === 'hidden') {
        if (mergeTimer !== null && pending) {
          // Came back and left again within the debounce window: continue the same period.
          window.clearTimeout(mergeTimer);
          mergeTimer = null;
          hiddenPerf = pendingStartPerf; // keep the original start (the brief visible gap is included)
          hiddenAtIso = pending.hidden_at;
          periodId = pending.period_id;
          pending = null;
        } else {
          hiddenPerf = performance.now();
          hiddenAtIso = clock.nowIso();
          periodId = crypto.randomUUID();
        }
      } else if (hiddenPerf !== null) {
        const duration = Math.max(0, Math.round(performance.now() - hiddenPerf));
        pending = { period_id: periodId, hidden_at: hiddenAtIso, visible_at: clock.nowIso(), duration_ms: duration };
        pendingStartPerf = hiddenPerf;
        hiddenPerf = null;
        mergeTimer = window.setTimeout(commit, Math.max(0, debounceMs));
      }
    }

    document.addEventListener('visibilitychange', onChange);
    return () => {
      disposed = true;
      document.removeEventListener('visibilitychange', onChange);
      if (mergeTimer !== null) window.clearTimeout(mergeTimer);
    };
  }, [api, clock, enabled, debounceMs]);
}
