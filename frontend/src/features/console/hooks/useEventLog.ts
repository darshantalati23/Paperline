import { useCallback, useEffect, useRef } from 'react';
import type { ConsoleApi } from '../api/consoleApi';
import type { TelemetryEvent } from '../types';

/**
 * Batched telemetry (`POST events`). Events are queued and flushed after a
 * short delay, or immediately when the page is being hidden/closed (using
 * `keepalive` so the browser still delivers the request). Failed batches are
 * re-queued (bounded) so an offline spell does not drop them.
 */
export function useEventLog(api: ConsoleApi, enabled: boolean) {
  const queue = useRef<TelemetryEvent[]>([]);
  const timer = useRef<number | null>(null);
  const sending = useRef(false);

  const flush = useCallback(
    async (keepalive = false) => {
      if (!enabled || sending.current || queue.current.length === 0) return;
      const batch = queue.current.splice(0, 50);
      sending.current = true;
      try {
        await api.sendEvents(batch, keepalive);
      } catch {
        queue.current = [...batch, ...queue.current].slice(0, 200);
      } finally {
        sending.current = false;
      }
    },
    [api, enabled],
  );

  const log = useCallback(
    (kind: TelemetryEvent['kind'], extra: { question_key?: string; payload?: Record<string, unknown> } = {}) => {
      if (!enabled) return;
      queue.current.push({ id: crypto.randomUUID(), kind, client_ts: new Date().toISOString(), ...extra });
      if (timer.current === null) {
        timer.current = window.setTimeout(() => {
          timer.current = null;
          void flush();
        }, 2500);
      }
    },
    [enabled, flush],
  );

  useEffect(() => {
    if (!enabled) return;
    const onHide = () => {
      if (document.visibilityState === 'hidden') void flush(true);
    };
    const onOnline = () => {
      log('client_online');
      void flush();
    };
    const onOffline = () => log('client_offline');
    document.addEventListener('visibilitychange', onHide);
    window.addEventListener('pagehide', onHide);
    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);
    return () => {
      document.removeEventListener('visibilitychange', onHide);
      window.removeEventListener('pagehide', onHide);
      window.removeEventListener('online', onOnline);
      window.removeEventListener('offline', onOffline);
      if (timer.current !== null) window.clearTimeout(timer.current);
    };
  }, [enabled, flush, log]);

  return { log, flush };
}
