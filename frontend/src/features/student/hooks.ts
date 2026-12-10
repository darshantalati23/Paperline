import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, errorMessage } from '@/lib/api';

/**
 * Like `useResource`, but keeps the thrown error object so pages can react to
 * specific API codes (`results_not_released`, `not_submitted` …).
 */
export function useLoad<T>(load: (signal: AbortSignal) => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const loadRef = useRef(load);
  loadRef.current = load;
  const generation = useRef(0);

  const run = useCallback(() => {
    const current = ++generation.current;
    const controller = new AbortController();
    setLoading(true);
    loadRef
      .current(controller.signal)
      .then((result) => {
        if (current !== generation.current) return;
        setData(result);
        setError(null);
      })
      .catch((err) => {
        if ((err as Error).name === 'AbortError' || current !== generation.current) return;
        setError(err);
      })
      .finally(() => {
        if (current === generation.current) setLoading(false);
      });
    return () => controller.abort();
  }, []);

  useEffect(() => run(), [run, ...deps]); // eslint-disable-line react-hooks/exhaustive-deps

  return {
    data,
    loading,
    error,
    message: error ? errorMessage(error) : null,
    apiError: error instanceof ApiError ? error : null,
    reload: run,
  };
}

/**
 * Clock anchored to the server's `server_now`, so "opens in 3 h" does not
 * depend on the device clock being right. Re-renders every `tickMs`.
 */
export function useServerNow(serverNowIso: string | undefined, tickMs = 15_000): number | null {
  const offset = useRef(0);
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    if (!serverNowIso) return;
    offset.current = new Date(serverNowIso).getTime() - Date.now();
    setNow(Date.now() + offset.current);
    const timer = window.setInterval(() => setNow(Date.now() + offset.current), tickMs);
    return () => window.clearInterval(timer);
  }, [serverNowIso, tickMs]);
  return now;
}
