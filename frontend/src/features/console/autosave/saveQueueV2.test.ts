import { beforeEach, describe, expect, it } from 'vitest';
import { ApiError } from '@/lib/api';
import type { SaveBody, SaveResult } from '../types';
import { clearUnsynced, loadUnsynced, localStorageStore, migrateLegacyUnsynced, SaveQueue, unsyncedKey, type PersistedEdit, type QueueNotice, type Scheduler } from './saveQueue';

/** Zero-delay scheduler: timers run on the next macrotask. */
const sched: Scheduler = { set: (fn, ms) => setTimeout(fn, Math.min(ms, 1)), clear: (h) => clearTimeout(h as ReturnType<typeof setTimeout>) };
const settle = () => new Promise((r) => setTimeout(r, 15));

interface Call { qkey: string; body: SaveBody; resolve: (r: SaveResult) => void; reject: (e: unknown) => void }
function setup() {
  const calls: Call[] = [];
  const notices: QueueNotice[] = [];
  let stored: Record<string, PersistedEdit> = {};
  let n = 0;
  const q = new SaveQueue({
    save: (qkey, body) => new Promise((resolve, reject) => calls.push({ qkey, body, resolve, reject })),
    refresh: async () => null,
    notify: (x) => notices.push(x),
    store: { load: () => stored, save: (e) => (stored = e) },
    scheduler: sched,
    newOpId: () => `op${++n}`,
    random: () => 0.5,
  });
  q.adoptServer({ q1: { payload: null, marked_for_review: false, visited: true, locked: false, revision: 0 }, q2: { payload: null, marked_for_review: false, visited: true, locked: false, revision: 0 } });
  const ok = (c: Call, revision: number) => c.resolve({ revision, payload: c.body.payload, marked_for_review: c.body.marked_for_review, locked: false });
  return { q, calls, notices, ok, stored: () => stored };
}
const err = (status: number, code: string, details?: unknown) => new ApiError(status, { code, message: code, details });

describe('SaveQueue: invigilator pause (409 attempt_paused)', () => {
  it('keeps the edit queued, reports it as unsynced and does not claim it saved', async () => {
    const { q, calls, notices, stored } = setup();
    q.edit('q1', { payload: { selected: 'a' } });
    await settle();
    calls[0].reject(err(409, 'attempt_paused', { paused_at: '2026-01-01T10:00:00Z' }));
    await settle();
    expect(notices).toEqual([{ kind: 'paused', pausedAt: '2026-01-01T10:00:00Z' }]);
    const snap = q.getSnapshot();
    expect(snap.status.unsynced).toBe(1);
    expect(snap.status.held).toBe(true);
    expect(snap.responses.q1.unsynced).toBe(true);
    expect(snap.responses.q1.payload).toEqual({ selected: 'a' }); // the student still sees what they chose
    expect(stored().q1.payload).toEqual({ selected: 'a' }); // and it survives a refresh
  });

  it('sends nothing while held, including new edits, then flushes after the resume', async () => {
    const { q, calls, notices, ok } = setup();
    q.edit('q1', { payload: { selected: 'a' } });
    await settle();
    calls[0].reject(err(409, 'attempt_paused'));
    await settle();
    expect(notices).toHaveLength(1);
    q.edit('q2', { payload: { value: 'x' } });
    q.edit('q1', { payload: { selected: 'b' } });
    q.retryAll();
    await settle();
    expect(calls).toHaveLength(1); // no further requests while paused
    expect(q.getSnapshot().status.unsynced).toBe(2);
    expect(await q.flush(50)).toBe(false); // flush does not wait for a paused attempt

    q.releaseHold();
    await settle();
    expect(calls).toHaveLength(3);
    const byQ = Object.fromEntries(calls.slice(1).map((c) => [c.qkey, c.body]));
    expect(byQ.q1.payload).toEqual({ selected: 'b' }); // newest intent wins
    expect(byQ.q1.base_revision).toBe(0);
    ok(calls[1], 1);
    ok(calls[2], 1);
    await settle();
    expect(q.getSnapshot().status).toMatchObject({ unsynced: 0, held: false, status: 'saved' });
  });

  it('replays the very request that hit the pause (same op_id) when nothing changed', async () => {
    const { q, calls } = setup();
    q.edit('q1', { payload: { selected: 'a' } });
    await settle();
    const firstOp = calls[0].body.op_id;
    calls[0].reject(err(409, 'attempt_paused'));
    await settle();
    q.releaseHold();
    await settle();
    expect(calls).toHaveLength(2);
    expect(calls[1].body.op_id).toBe(firstOp);
  });

  it('hold() before any request also stops sending', async () => {
    const { q, calls } = setup();
    q.hold();
    q.edit('q1', { payload: { selected: 'a' } });
    await settle();
    expect(calls).toHaveLength(0);
    q.releaseHold();
    await settle();
    expect(calls).toHaveLength(1);
  });
});

describe('SaveQueue: V2 rejections drop the edit and tell the student', () => {
  for (const code of ['response_limit_reached', 'question_time_expired', 'read_only_revisit', 'section_not_selected']) {
    it(code, async () => {
      const { q, calls, notices } = setup();
      q.edit('q1', { payload: { selected: 'a' } });
      await settle();
      calls[0].reject(err(code === 'response_limit_reached' ? 409 : 403, code));
      await settle();
      expect(notices).toEqual([{ kind: 'rejected', qkey: 'q1', code, message: code }]);
      expect(q.getSnapshot().status.unsynced).toBe(0);
      expect(q.getSnapshot().responses.q1.payload).toBeNull(); // back to the server's version
    });
  }
});

describe('SaveQueue: clears, review flags and rapid edits', () => {
  it('a clear is sent as payload null and a review flag alone is a normal write', async () => {
    const { q, calls, ok } = setup();
    q.edit('q1', { payload: { selected: 'a' } });
    await settle();
    ok(calls[0], 1);
    await settle();
    q.edit('q1', { payload: null });
    await settle();
    expect(calls[1].body.payload).toBeNull();
    ok(calls[1], 2);
    await settle();
    q.edit('q1', { marked: true });
    await settle();
    expect(calls[2].body).toMatchObject({ marked_for_review: true, payload: null, base_revision: 2 });
  });

  it('rapid edits during one in-flight request produce exactly one follow-up with a fresh op_id', async () => {
    const { q, calls, ok } = setup();
    q.edit('q1', { payload: { order: ['a', 'b'] } });
    await settle();
    for (const o of [['b', 'a'], ['a', 'b'], ['b', 'a']]) q.edit('q1', { payload: { order: o } });
    await settle();
    expect(calls).toHaveLength(1);
    ok(calls[0], 1);
    await settle();
    expect(calls).toHaveLength(2);
    expect(calls[1].body.payload).toEqual({ order: ['b', 'a'] });
    expect(calls[1].body.op_id).not.toBe(calls[0].body.op_id);
  });
});

describe('unsynced store: scoped by user and attempt', () => {
  beforeEach(() => localStorage.clear());
  const edit: PersistedEdit = { payload: { selected: 'a' }, marked: false, commit: false, baseRevision: 1, editedAt: 1 };

  it('uses paperline.unsynced.<userId>.<attemptId>', () => {
    expect(unsyncedKey(7, 'att-1')).toBe('paperline.unsynced.7.att-1');
    localStorageStore(7, 'att-1').save({ q1: edit });
    expect(localStorage.getItem('paperline.unsynced.7.att-1')).toBeTruthy();
    expect(localStorage.getItem('paperline.unsynced.att-1')).toBeNull();
  });

  it("never restores another user's data for the same attempt", () => {
    localStorageStore(7, 'att-1').save({ q1: edit });
    expect(loadUnsynced(8, 'att-1')).toEqual({});
    expect(loadUnsynced(7, 'att-1')).toEqual({ q1: edit });
    // Even if someone copies the record under another user's key, the envelope owner is checked.
    localStorage.setItem(unsyncedKey(8, 'att-1'), localStorage.getItem(unsyncedKey(7, 'att-1'))!);
    expect(loadUnsynced(8, 'att-1')).toEqual({});
    // ... and under another attempt's key.
    localStorage.setItem(unsyncedKey(7, 'att-2'), localStorage.getItem(unsyncedKey(7, 'att-1'))!);
    expect(loadUnsynced(7, 'att-2')).toEqual({});
  });

  it('ignores malformed or unversioned data', () => {
    localStorage.setItem(unsyncedKey(7, 'a'), '{not json');
    expect(loadUnsynced(7, 'a')).toEqual({});
    localStorage.setItem(unsyncedKey(7, 'b'), JSON.stringify({ q1: edit })); // raw record without envelope
    expect(loadUnsynced(7, 'b')).toEqual({});
  });

  it('an empty edit set removes the key; clear() removes new and legacy keys', () => {
    const store = localStorageStore(7, 'att-1');
    store.save({ q1: edit });
    store.save({});
    expect(localStorage.getItem(unsyncedKey(7, 'att-1'))).toBeNull();
    store.save({ q1: edit });
    localStorage.setItem('paperline.unsynced.att-1', '{}');
    clearUnsynced(7, 'att-1');
    expect(localStorage.getItem(unsyncedKey(7, 'att-1'))).toBeNull();
    expect(localStorage.getItem('paperline.unsynced.att-1')).toBeNull();
  });

  it('migrates a legacy key only when this browser belongs to the same user, and always deletes it', () => {
    localStorage.setItem('paperline.unsynced.att-1', JSON.stringify({ q1: edit }));
    localStorage.setItem('paperline.auth.user', '7');
    migrateLegacyUnsynced(7, 'att-1');
    expect(localStorage.getItem('paperline.unsynced.att-1')).toBeNull();
    expect(loadUnsynced(7, 'att-1')).toEqual({ q1: edit });

    localStorage.clear();
    localStorage.setItem('paperline.unsynced.att-2', JSON.stringify({ q1: edit }));
    localStorage.setItem('paperline.auth.user', '9'); // somebody else's browser data
    migrateLegacyUnsynced(7, 'att-2');
    expect(localStorage.getItem('paperline.unsynced.att-2')).toBeNull();
    expect(loadUnsynced(7, 'att-2')).toEqual({});

    localStorage.clear();
    localStorage.setItem('paperline.unsynced.att-3', JSON.stringify({ q1: edit })); // owner unknown
    migrateLegacyUnsynced(7, 'att-3');
    expect(loadUnsynced(7, 'att-3')).toEqual({});
  });

  it('discardPersisted() clears the attempt data after a submit', async () => {
    const { q } = setup();
    const store = localStorageStore(7, 'att-9');
    const q2 = new SaveQueue({ save: () => new Promise(() => undefined), refresh: async () => null, notify: () => undefined, store, scheduler: sched });
    q2.adoptServer({ q1: { payload: null, marked_for_review: false, visited: true, locked: false, revision: 0 } });
    q2.enablePersistence();
    q2.edit('q1', { payload: { selected: 'a' } });
    expect(localStorage.getItem(unsyncedKey(7, 'att-9'))).toBeTruthy();
    q2.discardPersisted();
    expect(localStorage.getItem(unsyncedKey(7, 'att-9'))).toBeNull();
    q2.edit('q1', { payload: { selected: 'b' } }); // later edits are not mirrored any more
    expect(localStorage.getItem(unsyncedKey(7, 'att-9'))).toBeNull();
    void q;
  });
});
