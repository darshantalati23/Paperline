import { describe, expect, it } from 'vitest';
import { ApiError } from '@/lib/api';
import type { SavedResponse } from '@/lib/types';
import type { SaveBody, SaveResult } from '../types';
import { SaveQueue, type PersistedEdit, type QueueNotice, type Scheduler } from './saveQueue';

/** Manually-advanced timers so debounce/back-off are deterministic. */
class FakeScheduler implements Scheduler {
  now = 0;
  private id = 0;
  private tasks = new Map<number, { at: number; fn: () => void }>();
  set(fn: () => void, ms: number) {
    const id = ++this.id;
    this.tasks.set(id, { at: this.now + ms, fn });
    return id;
  }
  clear(h: unknown) {
    this.tasks.delete(h as number);
  }
  async advance(ms: number) {
    const end = this.now + ms;
    for (;;) {
      const due = [...this.tasks.entries()].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
      if (!due) break;
      this.tasks.delete(due[0]);
      this.now = due[1].at;
      due[1].fn();
      await tick();
    }
    this.now = end;
  }
}
let cur: FakeScheduler | null = null;
/** Run due zero-delay timers, then let pending promise callbacks settle. */
const tick = async () => {
  await cur?.advance(0);
  await new Promise((r) => setTimeout(r, 0));
  await cur?.advance(0);
};

interface Call { qkey: string; body: SaveBody; resolve: (r: SaveResult) => void; reject: (e: unknown) => void }

function setup(opts: { refresh?: SavedResponse | null; persisted?: Record<string, PersistedEdit> } = {}) {
  const sched = new FakeScheduler();
  cur = sched;
  const calls: Call[] = [];
  const notices: QueueNotice[] = [];
  let stored: Record<string, PersistedEdit> = {};
  let n = 0;
  const q = new SaveQueue({
    save: (qkey, body) => new Promise((resolve, reject) => calls.push({ qkey, body, resolve, reject })),
    refresh: async () => opts.refresh ?? null,
    notify: (x) => notices.push(x),
    store: { load: () => opts.persisted ?? {}, save: (e) => (stored = e) },
    scheduler: sched,
    newOpId: () => `op${++n}`,
    random: () => 0.5,
  });
  q.adoptServer({ q1: { payload: null, marked_for_review: false, visited: true, locked: false, revision: 0 } });
  const ok = (c: Call, revision: number, locked = false) =>
    c.resolve({ revision, payload: c.body.payload, marked_for_review: c.body.marked_for_review, locked });
  return { q, sched, calls, notices, ok, stored: () => stored };
}

describe('SaveQueue', () => {
  it('sends one request per question at a time and then the newest state, in order', async () => {
    const { q, calls, ok } = setup();
    q.edit('q1', { payload: { selected: 'a' } });
    await tick();
    expect(calls).toHaveLength(1);
    q.edit('q1', { payload: { selected: 'b' } });
    q.edit('q1', { payload: { selected: 'c' } }); // coalesces with the previous queued edit
    await tick();
    expect(calls).toHaveLength(1); // still one in flight
    ok(calls[0], 1);
    await tick();
    expect(calls).toHaveLength(2);
    expect(calls[1].body.payload).toEqual({ selected: 'c' });
    expect(calls[1].body.base_revision).toBe(1); // advanced from the previous response
    expect(calls[1].body.op_id).not.toBe(calls[0].body.op_id);
    ok(calls[1], 2);
    await tick();
    expect(q.getSnapshot().status.status).toBe('saved');
  });

  it('debounces text edits', async () => {
    const { q, sched, calls } = setup();
    q.edit('q1', { payload: { value: 'p' } }, { debounceMs: 600 });
    await sched.advance(300);
    q.edit('q1', { payload: { value: 'pa' } }, { debounceMs: 600 });
    await sched.advance(500);
    expect(calls).toHaveLength(0);
    await sched.advance(200);
    expect(calls).toHaveLength(1);
    expect(calls[0].body.payload).toEqual({ value: 'pa' });
  });

  it('retries a transient failure with the same op_id and base_revision', async () => {
    const { q, sched, calls, ok } = setup();
    q.edit('q1', { payload: { selected: 'a' } });
    await tick();
    calls[0].reject(new ApiError(0, { code: 'network_error', message: 'offline' }));
    await tick();
    expect(q.getSnapshot().status.status).toBe('offline');
    await sched.advance(2000);
    expect(calls).toHaveLength(2);
    expect(calls[1].body.op_id).toBe(calls[0].body.op_id);
    expect(calls[1].body.base_revision).toBe(calls[0].body.base_revision);
    ok(calls[1], 1); // server replays success
    await tick();
    expect(q.getSnapshot().status.unsynced).toBe(0);
  });

  it('uses a new op_id once the content changes after a failure', async () => {
    const { q, sched, calls } = setup();
    q.edit('q1', { payload: { selected: 'a' } });
    await tick();
    calls[0].reject(new ApiError(503, { code: 'unavailable', message: 'x' }));
    await tick();
    expect(q.getSnapshot().status.status).toBe('failed');
    q.edit('q1', { payload: { selected: 'b' } });
    await sched.advance(0);
    await tick();
    expect(calls).toHaveLength(2);
    expect(calls[1].body.op_id).not.toBe(calls[0].body.op_id);
    expect(calls[1].body.payload).toEqual({ selected: 'b' });
  });

  it('on stale_revision adopts the server revision and re-applies the newer local edit', async () => {
    const fresh: SavedResponse = { payload: { selected: 'z' }, marked_for_review: false, visited: true, locked: false, revision: 7 };
    const { q, calls, ok } = setup({ refresh: fresh });
    q.edit('q1', { payload: { selected: 'a' } });
    await tick();
    calls[0].reject(new ApiError(409, { code: 'stale_revision', message: 'stale' }));
    await tick();
    await tick();
    expect(calls).toHaveLength(2);
    expect(calls[1].body.base_revision).toBe(7);
    expect(calls[1].body.payload).toEqual({ selected: 'a' });
    ok(calls[1], 8);
    await tick();
    expect(q.getSnapshot().responses.q1.payload).toEqual({ selected: 'a' });
  });

  it('stale_revision with an identical server copy needs no re-send', async () => {
    const fresh: SavedResponse = { payload: { selected: 'a' }, marked_for_review: false, visited: true, locked: false, revision: 3 };
    const { q, calls } = setup({ refresh: fresh });
    q.edit('q1', { payload: { selected: 'a' } });
    await tick();
    calls[0].reject(new ApiError(409, { code: 'stale_revision', message: 'stale' }));
    await tick();
    await tick();
    expect(calls).toHaveLength(1);
    expect(q.getSnapshot().status.unsynced).toBe(0);
  });

  it('halts on session_superseded and keeps the edit unsynced + persisted', async () => {
    const { q, calls, notices, stored } = setup();
    q.edit('q1', { payload: { selected: 'a' } });
    await tick();
    calls[0].reject(new ApiError(409, { code: 'session_superseded', message: 's' }));
    await tick();
    expect(notices).toEqual([{ kind: 'superseded' }]);
    expect(q.getSnapshot().status.halted).toBe(true);
    expect(q.edit('q1', { payload: { selected: 'b' } })).toBe(false);
    expect(stored().q1.payload).toEqual({ selected: 'a' });
  });

  it('reports attempt_closed and rejects locked writes by reverting the local edit', async () => {
    const a = setup();
    a.q.edit('q1', { payload: { selected: 'a' } });
    await tick();
    a.calls[0].reject(new ApiError(409, { code: 'attempt_closed', message: 'c' }));
    await tick();
    expect(a.notices[0]).toEqual({ kind: 'closed' });

    const b = setup();
    b.q.edit('q1', { payload: { selected: 'a' } });
    await tick();
    b.calls[0].reject(new ApiError(403, { code: 'question_locked', message: 'locked' }));
    await tick();
    expect(b.notices[0]).toMatchObject({ kind: 'rejected', code: 'question_locked' });
    expect(b.q.getSnapshot().responses.q1.payload).toBeNull();
    expect(b.q.getSnapshot().responses.q1.unsynced).toBe(false);
  });

  it('commit locks the answer and refuses further local edits', async () => {
    const { q, calls, ok } = setup();
    q.edit('q1', { payload: { selected: 'a' } }, { commit: true });
    await tick();
    expect(calls[0].body.commit).toBe(true);
    ok(calls[0], 1, true);
    await tick();
    expect(q.getSnapshot().responses.q1.locked).toBe(true);
    expect(q.edit('q1', { payload: { selected: 'b' } })).toBe(false);
  });

  it('flush sends immediately and resolves when synced; times out when the server is unreachable', async () => {
    const { q, sched, calls, ok } = setup();
    q.edit('q1', { payload: { value: 'x' } }, { debounceMs: 600 });
    const p = q.flush(3000);
    await tick();
    expect(calls).toHaveLength(1); // debounce bypassed
    ok(calls[0], 1);
    expect(await p).toBe(true);

    q.edit('q1', { payload: { value: 'xy' } });
    await tick();
    const p2 = q.flush(3000);
    calls[1].reject(new ApiError(0, { code: 'network_error', message: 'off' }));
    await sched.advance(3100);
    expect(await p2).toBe(false);
  });

  it('restores persisted edits unless the server already has them', async () => {
    const persisted: Record<string, PersistedEdit> = {
      q1: { payload: { selected: 'b' }, marked: true, commit: false, baseRevision: 0, editedAt: 1 },
      q2: { payload: { selected: 'a' }, marked: false, commit: false, baseRevision: 2, editedAt: 1 },
    };
    const { q, calls } = setup({ persisted });
    q.adoptServer({ q2: { payload: { selected: 'a' }, marked_for_review: false, visited: true, locked: false, revision: 3 } });
    expect(q.restore(persisted)).toBe(1);
    await tick();
    await tick();
    expect(calls).toHaveLength(1);
    expect(calls[0].qkey).toBe('q1');
    expect(calls[0].body.marked_for_review).toBe(true);
  });
});
