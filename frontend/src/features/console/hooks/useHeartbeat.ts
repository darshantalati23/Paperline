import { useEffect, useRef } from 'react';
import { ApiError } from '@/lib/api';
import type { ConsoleApi } from '../api/consoleApi';
import type { Announcement, HeartbeatResult } from '../types';

/** The server accepts one heartbeat per 15 s per attempt (docs/v2/analytics.md). */
export const HEARTBEAT_INTERVAL_MS = 15_000;

interface Options {
  api: ConsoleApi;
  enabled: boolean;
  /** Question the student is looking at (sent with every beat). */
  getQuestionKey: () => string | null;
  onAnnouncements: (list: Announcement[]) => void;
  onSuperseded: () => void;
  onClosed: () => void;
}

/**
 * Presence heartbeat: every 15 s, and right away (but never faster than the server allows) when the
 * page becomes visible/hidden or gains/loses focus. A `429 heartbeat_rate_limited` is honoured via its
 * `retry_after_seconds`; beats are coalesced so a burst of focus changes sends at most one request.
 * Beats also run while the attempt is paused (the server keeps accepting telemetry).
 */
export function useHeartbeat(opts: Options) {
  const latest = useRef(opts);
  useEffect(() => {
    latest.current = opts;
  });
  const { api, enabled } = opts;
  // The earliest time the server accepts the next beat. It outlives the effect below: re-running the effect
  // (for example when the console state is reloaded) must not send an immediate second beat and earn a 429.
  const gate = useRef(0);

  useEffect(() => {
    if (!enabled) return;
    let disposed = false;
    let inflight = false;
    let nextAllowed = gate.current;
    let timer: number | null = null;
    let timerAt = Infinity;

    function plan(atMs: number) {
      if (disposed) return;
      if (timer !== null && timerAt <= atMs) return; // an earlier beat is already planned
      if (timer !== null) window.clearTimeout(timer);
      timerAt = atMs;
      timer = window.setTimeout(() => {
        timer = null;
        timerAt = Infinity;
        void beat();
      }, Math.max(0, atMs - Date.now()));
    }

    async function beat() {
      if (disposed || inflight) return;
      if (Date.now() < nextAllowed) {
        plan(nextAllowed);
        return;
      }
      inflight = true;
      const sentAt = Date.now();
      nextAllowed = sentAt + HEARTBEAT_INTERVAL_MS + 250;
      gate.current = nextAllowed; // never sooner than the server's rate limit
      try {
        const res: HeartbeatResult = await api.heartbeat({
          visible: document.visibilityState === 'visible',
          focused: typeof document.hasFocus === 'function' ? document.hasFocus() : true,
          question_key: latest.current.getQuestionKey(),
          client_ts: new Date().toISOString(),
        });
        if (res?.announcements?.length) latest.current.onAnnouncements(res.announcements);
        plan(sentAt + Math.max(HEARTBEAT_INTERVAL_MS, (res?.next_in_seconds ?? 0) * 1000));
      } catch (err) {
        if (err instanceof ApiError && err.code === 'heartbeat_rate_limited') {
          const wait = Number((err.details as { retry_after_seconds?: number } | undefined)?.retry_after_seconds);
          nextAllowed = Date.now() + (Number.isFinite(wait) && wait > 0 ? wait * 1000 + 250 : HEARTBEAT_INTERVAL_MS);
          gate.current = nextAllowed;
          plan(nextAllowed);
        } else if (err instanceof ApiError && err.code === 'session_superseded') {
          latest.current.onSuperseded();
          plan(sentAt + HEARTBEAT_INTERVAL_MS * 2);
        } else if (err instanceof ApiError && err.code === 'attempt_closed') {
          latest.current.onClosed();
        } else {
          plan(sentAt + HEARTBEAT_INTERVAL_MS);
        }
      } finally {
        inflight = false;
      }
    }

    const soon = () => plan(Math.max(Date.now(), nextAllowed));
    document.addEventListener('visibilitychange', soon);
    window.addEventListener('focus', soon);
    window.addEventListener('blur', soon);
    window.addEventListener('online', soon);
    plan(Math.max(Date.now(), nextAllowed)); // first beat now (or when the server will take it)
    return () => {
      disposed = true;
      if (timer !== null) window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', soon);
      window.removeEventListener('focus', soon);
      window.removeEventListener('blur', soon);
      window.removeEventListener('online', soon);
    };
  }, [api, enabled]);
}
