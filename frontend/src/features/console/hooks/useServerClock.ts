import { useCallback, useEffect, useMemo, useRef } from 'react';
import type { ConsoleApi } from '../api/consoleApi';
import { ServerClock } from '../logic/serverClock';
import type { ClockResponse } from '../types';

/**
 * Owns the ServerClock and keeps it fresh: resync every 15 s (faster while paused, to notice the resume) and whenever the
 * page regains connectivity or visibility (a sleeping laptop or throttled
 * background tab can drift the monotonic timer relative to real time).
 */
export function useServerClock(api: ConsoleApi, active: boolean, onResponse: (r: ClockResponse) => void, intervalMs = 15_000) {
  const clock = useMemo(() => new ServerClock(), []);
  const handler = useRef(onResponse);
  useEffect(() => {
    handler.current = onResponse;
  });

  const sync = useCallback(async (): Promise<ClockResponse | null> => {
    const t0 = performance.now();
    try {
      const r = await api.clock();
      clock.sync(r.server_now, t0, performance.now());
      handler.current(r);
      return r;
    } catch {
      return null; // keep counting on the last good offset
    }
  }, [api, clock]);

  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(() => void sync(), intervalMs);
    const onVisible = () => {
      if (document.visibilityState === 'visible') void sync();
    };
    const onOnline = () => void sync();
    document.addEventListener('visibilitychange', onVisible);
    window.addEventListener('online', onOnline);
    return () => {
      window.clearInterval(id);
      document.removeEventListener('visibilitychange', onVisible);
      window.removeEventListener('online', onOnline);
    };
  }, [active, sync, intervalMs]);

  return { clock, sync };
}
