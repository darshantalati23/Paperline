import { useCallback, useEffect, useRef, useState } from 'react';
import { errorMessage } from './api';

/**
 * Load data from an async function and expose loading/error state.
 *
 *   const { data, error, loading, reload } = useResource(() => api.get<Exam[]>('/api/…'), [id]);
 *
 * Pass `pollMs` to refetch periodically (used by the live monitor). Stale
 * responses from superseded requests are ignored.
 */
export function useResource<T>(
  load: (signal: AbortSignal) => Promise<T>,
  deps: unknown[],
  options: { pollMs?: number; enabled?: boolean } = {},
) {
  const { pollMs, enabled = true } = options;
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(enabled);
  const generation = useRef(0);
  const loadRef = useRef(load);
  loadRef.current = load;

  const run = useCallback(async (quiet = false) => {
    const current = ++generation.current;
    const controller = new AbortController();
    if (!quiet) setLoading(true);
    try {
      const result = await loadRef.current(controller.signal);
      if (current === generation.current) {
        setData(result);
        setError(null);
      }
    } catch (err) {
      if ((err as Error).name !== 'AbortError' && current === generation.current) setError(errorMessage(err));
    } finally {
      if (current === generation.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!enabled) return;
    void run();
    if (!pollMs) return;
    const timer = window.setInterval(() => void run(true), pollMs);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, enabled, pollMs]);

  return { data, setData, error, loading, reload: () => run(true) };
}
