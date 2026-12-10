import { useEffect, useMemo, useRef, useSyncExternalStore } from 'react';
import type { ConsoleApi } from '../api/consoleApi';
import { localStorageStore, migrateLegacyUnsynced, SaveQueue, type QueueNotice } from '../autosave/saveQueue';
import { EMPTY_RESPONSE } from '../types';

/**
 * Creates the per-attempt SaveQueue and exposes its snapshot to React.
 * Browser connectivity changes re-derive the status text and retry at once.
 *
 * Unsynced answers are mirrored to localStorage under a key scoped by user AND attempt
 * (`paperline.unsynced.<userId>.<attemptId>`). Without a known user nothing is persisted (and nothing restored).
 */
export function useAutosave(api: ConsoleApi, userId: number | null, onNotice: (n: QueueNotice) => void) {
  const noticeRef = useRef(onNotice);
  useEffect(() => {
    noticeRef.current = onNotice;
  });

  const queue = useMemo(() => {
    const persist = !api.preview && userId !== null;
    if (persist) migrateLegacyUnsynced(userId, api.attemptId);
    return new SaveQueue({
      save: (qkey, body) => api.saveResponse(qkey, body),
      // On stale_revision: re-read the server's copy of that single question.
      refresh: async (qkey) => (await api.loadState()).responses[qkey] ?? EMPTY_RESPONSE,
      notify: (n) => noticeRef.current(n),
      // Preview keeps everything in memory; real attempts mirror unsynced edits to localStorage.
      store: persist ? localStorageStore(userId, api.attemptId) : undefined,
      deferPersistence: true,
      isOnline: () => navigator.onLine,
    });
  }, [api, userId]);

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
