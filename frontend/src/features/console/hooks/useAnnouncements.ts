import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ConsoleApi } from '../api/consoleApi';
import type { Announcement, TelemetryKind } from '../types';

type LogFn = (kind: TelemetryKind, extra?: { question_key?: string; payload?: Record<string, unknown> }) => void;

/**
 * Invigilator announcements. They arrive with heartbeats (unseen ones) and from
 * `GET announcements` (all, with a `seen` flag). A banner shows the newest unseen message until it is
 * dismissed; dismissing (or opening the list) sends `announcement_seen` once per message.
 */
export function useAnnouncements(api: ConsoleApi, enabled: boolean, log: LogFn) {
  const [items, setItems] = useState<Announcement[]>([]);
  const [seen, setSeen] = useState<Set<string>>(new Set());
  const reported = useRef<Set<string>>(new Set());
  const logRef = useRef(log);
  useEffect(() => {
    logRef.current = log;
  });

  const ingest = useCallback((list: Announcement[]) => {
    if (!list.length) return;
    setItems((prev) => {
      const byId = new Map(prev.map((a) => [String(a.id), a]));
      for (const a of list) byId.set(String(a.id), { ...byId.get(String(a.id)), ...a });
      return [...byId.values()].sort((a, b) => a.created_at.localeCompare(b.created_at));
    });
    const already = list.filter((a) => a.seen).map((a) => String(a.id));
    if (already.length) {
      already.forEach((id) => reported.current.add(id));
      setSeen((prev) => new Set([...prev, ...already]));
    }
  }, []);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    api
      .announcements()
      .then((list) => !cancelled && ingest(list))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [api, enabled, ingest]);

  const markSeen = useCallback((ids: Array<string | number>) => {
    const fresh = ids.map(String).filter((id) => !reported.current.has(id));
    if (!fresh.length) return;
    fresh.forEach((id) => {
      reported.current.add(id);
      logRef.current('announcement_seen', { payload: { announcement_id: id } });
    });
    setSeen((prev) => new Set([...prev, ...fresh]));
  }, []);

  const unseen = useMemo(() => items.filter((a) => !seen.has(String(a.id))), [items, seen]);
  return { announcements: items, unseen, ingest, markSeen };
}
