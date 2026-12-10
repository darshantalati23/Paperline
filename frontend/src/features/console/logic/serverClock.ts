/**
 * Server-authoritative clock.
 *
 * The device clock is never trusted for deadlines: it can be wrong or be
 * changed mid-exam. Instead each state/clock response gives us the server's
 * time; we pair it with the *midpoint* of the request on the monotonic
 * `performance.now()` timeline (assuming symmetric latency) and extrapolate
 * from there. Only `performance.now()` differences are used afterwards, so
 * wall-clock jumps are irrelevant.
 *
 *   serverNow(t) = serverAtSync + (perfNow(t) - perfMidpoint)
 */
export class ServerClock {
  private serverMs = 0;
  private perfMid = 0;
  private bestRtt = Infinity;
  private synced = false;

  constructor(private readonly perfNow: () => number = () => performance.now()) {
    // Until the first sync, fall back to the device clock (UI shows nothing time-critical yet).
    this.serverMs = Date.now();
    this.perfMid = this.perfNow();
  }

  get isSynced(): boolean {
    return this.synced;
  }

  /**
   * Record a server timestamp observed by a request that started at
   * `perfStart` and finished at `perfEnd` (both `performance.now()` values).
   * A sample with a notably worse round-trip than the best seen so far is
   * ignored (a slow response says less about the offset), unless the best
   * sample is old enough that drift matters.
   */
  sync(serverNowIso: string, perfStart: number, perfEnd: number): void {
    const server = Date.parse(serverNowIso);
    if (!Number.isFinite(server)) return;
    const rtt = Math.max(0, perfEnd - perfStart);
    const age = perfEnd - this.perfMid;
    if (this.synced && rtt > this.bestRtt * 3 + 250 && age < 120_000) return;
    this.serverMs = server;
    this.perfMid = perfStart + rtt / 2;
    this.bestRtt = this.synced ? Math.min(this.bestRtt * 1.5 + 50, rtt) : rtt;
    this.synced = true;
  }

  /** Current server time in epoch milliseconds. */
  now(): number {
    return this.serverMs + (this.perfNow() - this.perfMid);
  }

  nowIso(): string {
    return new Date(this.now()).toISOString();
  }

  /** Milliseconds until an ISO instant (negative once passed). */
  msUntil(iso: string | null | undefined): number {
    if (!iso) return Infinity;
    return Date.parse(iso) - this.now();
  }
}
