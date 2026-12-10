/**
 * Autosave engine: framework-free so ordering / op_id rules are unit-testable.
 *
 * Rules
 *  - At most ONE request in flight per question. Edits made meanwhile only
 *    update the *desired* state (and bump `seq`); when the request finishes
 *    the newest desired state is sent next, so the server always converges on
 *    the latest local state and writes for one question arrive in order.
 *  - `op_id` identifies a *request body*. A transient failure (network/5xx)
 *    is retried with the SAME op_id and base_revision: if the first attempt
 *    actually landed and only the response was lost, the server recognises
 *    the replay (200 with stored state) instead of reporting a conflict.
 *    A new edit gets a new op_id.
 *  - `base_revision` is the revision we last confirmed. It is advanced from
 *    each successful response.
 *  - 409 stale_revision: our base is out of date (typically an earlier write
 *    landed whose response we lost, or the other tab wrote before takeover).
 *    We fetch the server's copy of that question, adopt its revision, and
 *    re-apply our desired state on top. This is correct because the desired
 *    state always represents the student's most recent intent in THIS
 *    (the only current-session) window; the server's value is older by
 *    construction. Exceptions: if the server copy is `locked` we discard our
 *    edit, and if it already equals our desired state we just mark it synced.
 *  - Unsynced edits are mirrored to a persistent store so a refresh, crash or
 *    offline spell cannot lose them.
 *  - Exceptional pause (409 attempt_paused): writes are HELD, not failed. The
 *    edits stay queued (and persisted), are never claimed as saved, and are
 *    sent after `releaseHold()` once the invigilator resumes the attempt.
 */
import { ApiError } from '@/lib/api';
import type { ResponsePayload, SavedResponse } from '@/lib/types';
import { newOpId, normalizePayload, payloadEquals } from '../logic/payload';
import type { LocalResponse, SaveBody, SaveResult, SaveStatusInfo } from '../types';

export interface PersistedEdit {
  payload: ResponsePayload;
  marked: boolean;
  commit: boolean;
  baseRevision: number;
  editedAt: number;
}

export interface UnsyncedStore {
  load(): Record<string, PersistedEdit>;
  save(edits: Record<string, PersistedEdit>): void;
  /** Remove every local trace of this attempt's unsynced answers. */
  clear?(): void;
}

export type QueueNotice =
  | { kind: 'superseded' }
  | { kind: 'closed' }
  | { kind: 'paused'; pausedAt: string | null }
  | { kind: 'rejected'; qkey: string; code: string; message: string };

export interface Scheduler {
  set(fn: () => void, ms: number): unknown;
  clear(handle: unknown): void;
}

export interface QueueDeps {
  save(qkey: string, body: SaveBody): Promise<SaveResult>;
  /** Fetch the server's current copy of one question (for stale_revision recovery). */
  refresh(qkey: string): Promise<SavedResponse | null>;
  notify(n: QueueNotice): void;
  store?: UnsyncedStore;
  scheduler?: Scheduler;
  newOpId?: () => string;
  /**
   * Do not write the persistent store until `restore()`/`enablePersistence()`.
   * Without this, the first state adoption would wipe edits saved by a previous page life
   * before they had a chance to be restored.
   */
  deferPersistence?: boolean;
  isOnline?: () => boolean;
  now?: () => number;
  random?: () => number;
}

interface Inflight {
  opId: string;
  seq: number;
  body: SaveBody;
  commitSent: boolean;
}

interface Entry {
  key: string;
  server: { revision: number; payload: ResponsePayload; marked: boolean; locked: boolean; visited: boolean };
  desired: { payload: ResponsePayload; marked: boolean };
  seq: number;
  syncedSeq: number;
  commitPending: boolean;
  requestActive: boolean;
  /** Body of the last transiently-failed request, to be replayed verbatim. */
  retryBody: Inflight | null;
  timer: unknown;
  retryTimer: unknown;
  failures: number;
  staleCount: number;
  failedPermanently: boolean;
  lastWasNetwork: boolean;
  editedAt: number;
}

export interface QueueSnapshot {
  responses: Record<string, LocalResponse>;
  status: SaveStatusInfo;
}

export class SaveQueue {
  private entries = new Map<string, Entry>();
  private listeners = new Set<() => void>();
  private snapshot: QueueSnapshot = { responses: {}, status: { status: 'saved', unsynced: 0, halted: false } };
  private halted = false;
  private held = false;
  private persistEnabled: boolean;
  private flushWaiters: Array<() => void> = [];
  private readonly sched: Scheduler;
  private readonly makeOpId: () => string;

  constructor(private readonly deps: QueueDeps) {
    this.sched = deps.scheduler ?? {
      set: (fn, ms) => setTimeout(fn, ms),
      clear: (h) => clearTimeout(h as ReturnType<typeof setTimeout>),
    };
    this.makeOpId = deps.newOpId ?? newOpId;
    this.persistEnabled = !deps.deferPersistence;
  }

  // ---- subscription (useSyncExternalStore) -------------------------------------

  subscribe = (cb: () => void): (() => void) => {
    this.listeners.add(cb);
    return () => this.listeners.delete(cb);
  };

  getSnapshot = (): QueueSnapshot => this.snapshot;

  private emit(): void {
    const responses: Record<string, LocalResponse> = {};
    let unsynced = 0;
    let anyFailed = false;
    let anyNetwork = false;
    for (const e of this.entries.values()) {
      const dirty = e.syncedSeq < e.seq;
      if (dirty) {
        unsynced++;
        if (e.failures > 0 || e.failedPermanently) {
          anyFailed = true;
          if (e.lastWasNetwork) anyNetwork = true;
        }
      }
      responses[e.key] = {
        payload: e.desired.payload,
        marked: e.desired.marked,
        visited: e.server.visited,
        locked: e.server.locked,
        unsynced: dirty,
      };
    }
    const offline = this.deps.isOnline ? !this.deps.isOnline() : false;
    let status: SaveStatusInfo['status'] = 'saved';
    if (unsynced > 0) {
      if (offline || anyNetwork) status = 'offline';
      else if (anyFailed) status = 'failed';
      else status = 'saving';
    }
    this.snapshot = { responses, status: { status, unsynced, halted: this.halted, held: this.held } };
    this.listeners.forEach((l) => l());
    this.persist();
    if (unsynced === 0) this.releaseWaiters();
  }

  // ---- hydration -------------------------------------------------------------

  /** Adopt server responses. Entries with pending local work keep their desired value. */
  adoptServer(responses: Record<string, SavedResponse>, opts: { visitedKeys?: Iterable<string> } = {}): void {
    for (const [key, r] of Object.entries(responses)) {
      const e = this.ensure(key);
      const idle = e.syncedSeq === e.seq && !e.requestActive;
      e.server = { revision: r.revision, payload: r.payload, marked: r.marked_for_review, locked: r.locked, visited: r.visited || e.server.visited };
      if (idle) e.desired = { payload: r.payload, marked: r.marked_for_review };
    }
    for (const k of opts.visitedKeys ?? []) this.ensure(k).server.visited = true;
    this.emit();
  }

  /**
   * Re-apply edits persisted by a previous page life. Call only when the
   * attempt is still writable. Edits identical to the server copy are dropped.
   */
  restore(persisted: Record<string, PersistedEdit>): number {
    this.persistEnabled = true;
    let restored = 0;
    for (const [key, p] of Object.entries(persisted)) {
      const e = this.ensure(key);
      if (e.server.locked) continue;
      if (payloadEquals(p.payload, e.server.payload) && p.marked === e.server.marked && !p.commit) continue;
      e.desired = { payload: normalizePayload(p.payload), marked: p.marked };
      e.commitPending = p.commit;
      e.editedAt = p.editedAt;
      e.seq++;
      restored++;
    }
    this.emit();
    for (const e of this.entries.values()) if (e.syncedSeq < e.seq) this.schedule(e, 0);
    return restored;
  }

  /** Re-emit (e.g. the browser went offline/online, so the derived status changed). */
  touch(): void {
    this.emit();
  }

  /** Allow writing the store without restoring anything (nothing to restore). */
  enablePersistence(): void {
    this.persistEnabled = true;
    this.persist();
  }

  /** Forget persisted edits (attempt finished: they can never be sent). */
  discardPersisted(): void {
    this.persistEnabled = false;
    if (this.deps.store?.clear) this.deps.store.clear();
    else this.deps.store?.save({});
  }

  hasEntry(key: string): boolean {
    return this.entries.has(key);
  }

  // ---- editing ---------------------------------------------------------------

  /**
   * Record a local edit. Returns false if the answer is locked (edit refused).
   * `debounceMs` coalesces keystrokes; selections pass 0.
   */
  edit(qkey: string, change: { payload?: ResponsePayload; marked?: boolean }, opts: { debounceMs?: number; commit?: boolean } = {}): boolean {
    if (this.halted) return false;
    const e = this.ensure(qkey);
    if (e.server.locked) return false;
    const next = {
      payload: change.payload !== undefined ? normalizePayload(change.payload) : e.desired.payload,
      marked: change.marked ?? e.desired.marked,
    };
    const changed = !payloadEquals(next.payload, e.desired.payload) || next.marked !== e.desired.marked;
    if (!changed && !opts.commit) return true;
    e.desired = next;
    if (opts.commit) e.commitPending = true;
    if (changed || opts.commit) {
      e.seq++;
      e.editedAt = (this.deps.now ?? Date.now)();
      e.failedPermanently = false;
      e.staleCount = 0;
    }
    this.emit();
    this.schedule(e, opts.debounceMs ?? 0);
    return true;
  }

  /** Mark a question visited locally (server learns via `navigate`). */
  markVisited(qkey: string): void {
    const e = this.ensure(qkey);
    if (!e.server.visited) {
      e.server.visited = true;
      this.emit();
    }
  }

  setLocked(qkey: string, locked: boolean): void {
    this.ensure(qkey).server.locked = locked;
    this.emit();
  }

  /** Hold writes while the attempt is paused by an invigilator. Edits are kept and shown as unsynced. */
  hold(): void {
    if (this.held) return;
    this.held = true;
    for (const e of this.entries.values()) this.clearTimers(e);
    this.emit();
    this.releaseWaiters();
  }

  /** The pause is over: send everything that was queued meanwhile (same op ids are fine, replays are safe). */
  releaseHold(): void {
    if (!this.held) return;
    this.held = false;
    for (const e of this.entries.values()) {
      e.failures = 0;
      if (e.syncedSeq < e.seq || e.commitPending) this.schedule(e, 0);
    }
    this.emit();
  }

  /** Stop all writes (session superseded / attempt closed). Unsynced edits stay persisted. */
  halt(): void {
    this.halted = true;
    for (const e of this.entries.values()) this.clearTimers(e);
    this.emit();
    this.releaseWaiters();
  }

  /** Resume after takeover; dirty entries are re-based on fresh server state by adoptServer. */
  resume(): void {
    this.halted = false;
    for (const e of this.entries.values()) {
      e.retryBody = null; // the old session's op ids are meaningless now
      e.failures = 0;
      if (e.syncedSeq < e.seq) this.schedule(e, 0);
    }
    this.emit();
  }

  /** Forget retry back-off and send everything now (online event, "Retry" button). */
  retryAll(): void {
    if (this.halted || this.held) return;
    for (const e of this.entries.values()) {
      if (e.syncedSeq < e.seq) {
        e.failedPermanently = false;
        this.clearTimers(e);
        this.schedule(e, 0);
      }
    }
    this.emit();
  }

  /**
   * Cancel debounces, send everything now and resolve when nothing is unsynced
   * (true) or when `timeoutMs` passes / the queue is halted (false). Used
   * before navigation and submission.
   */
  flush(timeoutMs = 5000): Promise<boolean> {
    if (this.halted || this.held) return Promise.resolve(this.snapshot.status.unsynced === 0);
    for (const e of this.entries.values()) {
      if (e.syncedSeq < e.seq && !e.requestActive) {
        this.clearTimers(e);
        this.schedule(e, 0);
      }
    }
    if (this.snapshot.status.unsynced === 0) return Promise.resolve(true);
    return new Promise<boolean>((resolve) => {
      let done = false;
      const finish = (v: boolean) => {
        if (done) return;
        done = true;
        this.sched.clear(handle);
        resolve(v);
      };
      const handle = this.sched.set(() => finish(false), timeoutMs);
      this.flushWaiters.push(() => finish(this.snapshot.status.unsynced === 0));
    });
  }

  private releaseWaiters(): void {
    const w = this.flushWaiters;
    this.flushWaiters = [];
    w.forEach((f) => f());
  }

  /** Dispose timers (unmount). */
  dispose(): void {
    for (const e of this.entries.values()) this.clearTimers(e);
    this.listeners.clear();
  }

  // ---- internals -------------------------------------------------------------

  private ensure(key: string): Entry {
    let e = this.entries.get(key);
    if (!e) {
      e = {
        key,
        server: { revision: 0, payload: null, marked: false, locked: false, visited: false },
        desired: { payload: null, marked: false },
        seq: 0,
        syncedSeq: 0,
        commitPending: false,
        requestActive: false,
        retryBody: null,
        timer: null,
        retryTimer: null,
        failures: 0,
        staleCount: 0,
        failedPermanently: false,
        lastWasNetwork: false,
        editedAt: 0,
      };
      this.entries.set(key, e);
    }
    return e;
  }

  private clearTimers(e: Entry): void {
    if (e.timer) this.sched.clear(e.timer);
    if (e.retryTimer) this.sched.clear(e.retryTimer);
    e.timer = null;
    e.retryTimer = null;
  }

  private schedule(e: Entry, delay: number): void {
    if (this.halted || this.held) return;
    if (e.timer) this.sched.clear(e.timer);
    if (e.requestActive) {
      // The in-flight request will pick up the newest desired state when it ends.
      e.timer = null;
      return;
    }
    if (e.retryTimer && delay > 0) return; // already backing off
    if (e.retryTimer) { this.sched.clear(e.retryTimer); e.retryTimer = null; }
    e.timer = this.sched.set(() => {
      e.timer = null;
      void this.send(e);
    }, delay);
  }

  private async send(e: Entry): Promise<void> {
    if (this.halted || this.held || e.requestActive || (e.syncedSeq >= e.seq && !e.commitPending)) return;
    // Reuse the failed request verbatim if nothing changed since; otherwise a new request.
    let req: Inflight;
    if (e.retryBody && e.retryBody.seq === e.seq) {
      req = e.retryBody;
    } else {
      const commit = e.commitPending;
      req = {
        opId: this.makeOpId(),
        seq: e.seq,
        commitSent: commit,
        body: {
          payload: e.desired.payload,
          marked_for_review: e.desired.marked,
          base_revision: e.server.revision,
          op_id: '',
          commit,
        },
      };
      req.body.op_id = req.opId;
    }
    e.retryBody = null;
    e.requestActive = true;
    this.emit();
    try {
      const res = await this.deps.save(e.key, req.body);
      e.requestActive = false;
      e.failures = 0;
      e.staleCount = 0;
      e.lastWasNetwork = false;
      e.server = {
        ...e.server,
        revision: res.revision,
        payload: res.payload ?? null,
        marked: res.marked_for_review ?? req.body.marked_for_review,
        locked: !!res.locked,
      };
      e.syncedSeq = Math.max(e.syncedSeq, req.seq);
      if (req.commitSent) e.commitPending = false;
      if (e.server.locked && e.syncedSeq < e.seq) {
        // Committed: later edits can no longer be accepted.
        e.syncedSeq = e.seq;
        e.desired = { payload: e.server.payload, marked: e.server.marked };
      }
      this.emit();
      if (e.syncedSeq < e.seq || e.commitPending) this.schedule(e, 0);
    } catch (err) {
      e.requestActive = false;
      await this.onError(e, req, err);
    }
  }

  private async onError(e: Entry, req: Inflight, err: unknown): Promise<void> {
    if (!(err instanceof ApiError)) {
      this.failTransient(e, req, true);
      return;
    }
    if (err.isTransient) {
      this.failTransient(e, req, err.status === 0);
      return;
    }
    switch (err.code) {
      case 'session_superseded':
        this.halt();
        this.deps.notify({ kind: 'superseded' });
        return;
      case 'attempt_closed':
        this.halt();
        this.deps.notify({ kind: 'closed' });
        return;
      case 'attempt_paused': {
        // Not a failure of the edit: keep it queued and replay it verbatim after the resume.
        e.retryBody = req;
        const at = (err.details as { paused_at?: string } | undefined)?.paused_at ?? null;
        this.hold();
        this.deps.notify({ kind: 'paused', pausedAt: at });
        return;
      }
      case 'stale_revision': {
        e.staleCount++;
        if (e.staleCount > 3) return this.failPermanent(e, err);
        const fresh = await this.deps.refresh(e.key).catch(() => null);
        if (!fresh) return this.failTransient(e, req, false);
        e.server = { ...e.server, revision: fresh.revision, payload: fresh.payload, marked: fresh.marked_for_review, locked: fresh.locked, visited: fresh.visited || e.server.visited };
        if (fresh.locked) return this.rejectEdit(e, 'question_locked', 'This answer was already locked.');
        if (payloadEquals(fresh.payload, e.desired.payload) && fresh.marked_for_review === e.desired.marked && !e.commitPending) {
          e.syncedSeq = e.seq;
          this.emit();
          return;
        }
        this.emit();
        this.schedule(e, 0); // re-apply the newer local edit with the adopted revision
        return;
      }
      case 'question_locked':
      case 'section_locked':
      case 'navigation_forbidden':
      case 'invalid_response':
      case 'response_limit_reached':
      case 'question_time_expired':
      case 'read_only_revisit':
      case 'section_not_selected':
        return this.rejectEdit(e, err.code, err.message);
      default:
        return this.failPermanent(e, err);
    }
  }

  private rejectEdit(e: Entry, code: string, message: string): void {
    // Drop the local edit and show the server's version again.
    e.syncedSeq = e.seq;
    e.commitPending = false;
    e.desired = { payload: e.server.payload, marked: e.server.marked };
    if (code === 'question_locked') e.server.locked = true;
    this.emit();
    this.deps.notify({ kind: 'rejected', qkey: e.key, code, message });
  }

  private failPermanent(e: Entry, _err: unknown): void {
    e.failedPermanently = true;
    e.lastWasNetwork = false;
    this.emit();
  }

  private failTransient(e: Entry, req: Inflight, network: boolean): void {
    e.failures++;
    e.lastWasNetwork = network;
    e.retryBody = req;
    // Exponential back-off with jitter, capped, so a recovering server isn't hammered.
    const base = Math.min(15_000, 1000 * 2 ** Math.min(e.failures - 1, 4));
    const delay = base * (0.75 + 0.5 * (this.deps.random ?? Math.random)());
    this.emit();
    if (e.retryTimer) this.sched.clear(e.retryTimer);
    e.retryTimer = this.sched.set(() => {
      e.retryTimer = null;
      void this.send(e);
    }, delay);
  }

  private persist(): void {
    if (!this.deps.store || !this.persistEnabled) return;
    const out: Record<string, PersistedEdit> = {};
    for (const e of this.entries.values()) {
      if (e.syncedSeq < e.seq || e.commitPending) {
        out[e.key] = {
          payload: e.desired.payload,
          marked: e.desired.marked,
          commit: e.commitPending,
          baseRevision: e.server.revision,
          editedAt: e.editedAt,
        };
      }
    }
    this.deps.store.save(out);
  }
}

/** Storage keys for unsynced edits. Scoped by user AND attempt so one person's answers can never be restored for another. */
export const unsyncedKey = (userId: number | string, attemptId: string) => `paperline.unsynced.${userId}.${attemptId}`;
const legacyUnsyncedKey = (attemptId: string) => `paperline.unsynced.${attemptId}`;
const OWNER_KEY = 'paperline.auth.user'; // written by lib/localData.syncLocalDataOwner

interface StoredEnvelope {
  v: 2;
  userId: string;
  attemptId: string;
  edits: Record<string, PersistedEdit>;
}

function isEdits(x: unknown): x is Record<string, PersistedEdit> {
  return !!x && typeof x === 'object' && !Array.isArray(x);
}

/**
 * Pre-V2 builds stored edits unscoped under `paperline.unsynced.<attemptId>`. Such a record is only
 * adopted when this browser's recorded owner is the current user (otherwise it is deleted unread);
 * either way the legacy key is removed so it can never be restored for somebody else.
 */
export function migrateLegacyUnsynced(userId: number | string, attemptId: string, storage: Storage = localStorage): void {
  try {
    const legacy = storage.getItem(legacyUnsyncedKey(attemptId));
    if (legacy === null) return;
    storage.removeItem(legacyUnsyncedKey(attemptId));
    const owner = storage.getItem(OWNER_KEY);
    if (owner === null || owner !== String(userId)) return;
    if (storage.getItem(unsyncedKey(userId, attemptId)) !== null) return;
    const edits = JSON.parse(legacy) as unknown;
    if (!isEdits(edits) || Object.keys(edits).length === 0) return;
    const env: StoredEnvelope = { v: 2, userId: String(userId), attemptId, edits };
    storage.setItem(unsyncedKey(userId, attemptId), JSON.stringify(env));
  } catch {
    /* unreadable legacy data is simply ignored */
  }
}

/** Remove every local trace of one attempt's unsynced answers (new and legacy keys). */
export function clearUnsynced(userId: number | string, attemptId: string, storage: Storage = localStorage): void {
  try {
    storage.removeItem(unsyncedKey(userId, attemptId));
    storage.removeItem(legacyUnsyncedKey(attemptId));
  } catch {
    /* ignore */
  }
}

/** Read persisted edits for this user + attempt only. Wrong owner/attempt or malformed data yields nothing. */
export function loadUnsynced(userId: number | string, attemptId: string, storage: Storage = localStorage): Record<string, PersistedEdit> {
  try {
    const raw = storage.getItem(unsyncedKey(userId, attemptId));
    if (!raw) return {};
    const env = JSON.parse(raw) as Partial<StoredEnvelope>;
    if (env?.v !== 2 || env.userId !== String(userId) || env.attemptId !== attemptId || !isEdits(env.edits)) return {};
    return env.edits;
  } catch {
    return {};
  }
}

/** localStorage-backed store, keyed per user and attempt. Tolerates storage being unavailable. */
export function localStorageStore(userId: number | string, attemptId: string): UnsyncedStore {
  const key = unsyncedKey(userId, attemptId);
  return {
    load() {
      return loadUnsynced(userId, attemptId);
    },
    clear() {
      clearUnsynced(userId, attemptId);
    },
    save(edits) {
      try {
        if (Object.keys(edits).length === 0) localStorage.removeItem(key);
        else {
          const env: StoredEnvelope = { v: 2, userId: String(userId), attemptId, edits };
          localStorage.setItem(key, JSON.stringify(env));
        }
      } catch {
        /* storage full / blocked: autosave still works, only crash-recovery is lost */
      }
    },
  };
}
