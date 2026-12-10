import { useEffect, useMemo, useRef, useSyncExternalStore } from 'react';
import type { ConsoleApi } from '../api/consoleApi';
import { localStorageStore, SaveQueue, type QueueNotice } from '../autosave/saveQueue';
import { EMPTY_RESPONSE } from '../types';

/**
 * Creates the per-attempt SaveQueue and exposes its snapshot to React.
 * Browser connectivity changes re-derive the status text and retry at once.
 */
export function useAutosave(api: ConsoleApi, onNotice: (n: QueueNotice) => void) {
  const noticeRef = useRef(onNotice);
  useEffect(() => {
    noticeRef.current = onNotice;
  });

  const queue = useMemo(
    () =>
      new SaveQueue({
        save: (qkey, body) => api.saveResponse(qkey, body),
        // On stale_revision: re-read the server's copy of that single question.
        refresh: async (qkey) => (await api.loadState()).responses[qkey] ?? EMPTY_RESPONSE,
        notify: (n) => noticeRef.current(n),
        // Preview keeps everything in memory; real attempts mirror unsynced edits to localStorage.
        store: api.preview ? undefined : localStorageStore(api.attemptId),
        deferPersistence: true,
        isOnline: () => navigator.onLine,
      }),
    [api],
  );

  useEffect(() => {
    const online = () => queue.retryAll();
    const offline = () => queue.touch();
    window.addEventListener('online', online);
    window.addEventListener('offline', offline);
    return () => {
      window.removeEventListener('online', online);
      window.removeEventListener('offline', offline);
      queue.dispose();
    };
  }, [queue]);

  const snapshot = useSyncExternalStore(queue.subscribe, queue.getSnapshot);
  return { queue, snapshot };
}
