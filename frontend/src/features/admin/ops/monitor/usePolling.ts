import { useCallback, useEffect, useRef, useState } from 'react';
import { errorMessage } from '@/lib/api';

/**
 * Polls `load` every `baseMs`. Pauses while the tab is hidden, fetches at once when it comes back,
 * and backs off exponentially (x2 up to `maxMs`) while requests fail so a struggling server is not hammered.
 * `failures` > 0 means "reconnecting"; the last good `data` stays on screen.
 */
export function usePolling<T>(
  load: (signal: AbortSignal) => Promise<T>,
  deps: unknown[],
  { baseMs = 10_000, maxMs = 60_000, visible = true }: { baseMs?: number; maxMs?: number; visible?: boolean } = {},
) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [failures, setFailures] = useState(0);
  const [loading, setLoading] = useState(true);
  const [fetchedAt, setFetchedAt] = useState<number | null>(null);
  const [nextInMs, setNextInMs] = useState<number | null>(null);
  const loadRef = useRef(load);
  loadRef.current = load;
  const failuresRef = useRef(0);
  const generation = useRef(0);
  const timer = useRef<number | undefined>(undefined);
  const controller = useRef<AbortController | null>(null);
  const [tick, setTick] = useState(0);

  const run = useCallback(async () => {
    window.clearTimeout(timer.current);
    controller.current?.abort();
    const mine = ++generation.current;
    const ctl = new AbortController();
    controller.current = ctl;
    try {
      const result = await loadRef.current(ctl.signal);
      if (mine !== generation.current) return;
      setData(result);
      setError(null);
      setFetchedAt(Date.now());
      failuresRef.current = 0;
      setFailures(0);
    } catch (err) {
      if ((err as Error).name === 'AbortError' || mine !== generation.current) return;
      failuresRef.current += 1;
      setFailures(failuresRef.current);
      setError(errorMessage(err));
    } finally {
      if (mine === generation.current) {
        setLoading(false);
        const delay = Math.min(maxMs, baseMs * 2 ** failuresRef.current);
        setNextInMs(delay);
        timer.current = window.setTimeout(() => setTick((t) => t + 1), delay);
      }
    }
  }, [baseMs, maxMs]);

  useEffect(() => {
    if (!visible) {
      window.clearTimeout(timer.current);
      setNextInMs(null);
      return;
    }
    void run();
    return () => {
      window.clearTimeout(timer.current);
      controller.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, visible, tick, run]);

  const reload = useCallback(() => {
    setTick((t) => t + 1);
  }, []);

  return { data, error, failures, loading, fetchedAt, nextInMs, reload };
}
