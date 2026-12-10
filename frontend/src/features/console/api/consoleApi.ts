/**
 * Console data access. One interface, two implementations:
 *  - RemoteApi  : the real student attempt endpoints (ARCHITECTURE §8)
 *  - PreviewApi : admin preview; everything stays in memory (see previewApi.ts)
 * The console component only sees `ConsoleApi`, so preview and live attempts
 * share the exact same UI and logic.
 */
import { request } from '@/lib/api';
import type { ConsoleState } from '@/lib/types';
import type { Announcement, ClockResponse, HeartbeatBody, HeartbeatResult, SaveBody, SaveResult, TelemetryEvent, VisibilityPeriod, VisibilityResult } from '../types';

export interface ConsoleApi {
  readonly preview: boolean;
  readonly attemptId: string;
  loadState(): Promise<ConsoleState>;
  clock(): Promise<ClockResponse>;
  saveResponse(qkey: string, body: SaveBody): Promise<SaveResult>;
  navigate(qkey: string, opId: string): Promise<void>;
  finishSection(sectionId: string): Promise<void>;
  submit(opId: string): Promise<unknown>;
  takeover(): Promise<void>;
  sendEvents(events: TelemetryEvent[], keepalive?: boolean): Promise<void>;
  reportVisibility(period: VisibilityPeriod): Promise<VisibilityResult | null>;
  /** V2 telemetry: at most one per 15 s; the response may carry unseen announcements. */
  heartbeat(body: HeartbeatBody): Promise<HeartbeatResult>;
  announcements(): Promise<Announcement[]>;
  /** V2 optional sections: the final selection of exactly `choose` sections. */
  selectSections(sectionIds: string[]): Promise<void>;
}

// --- session token (per browser tab) ---------------------------------------------

const sessionKey = (attemptId: string) => `paperline.session.${attemptId}`;

export function getSessionToken(attemptId: string): string | null {
  try {
    return sessionStorage.getItem(sessionKey(attemptId));
  } catch {
    return null;
  }
}

export function setSessionToken(attemptId: string, token: string): void {
  try {
    sessionStorage.setItem(sessionKey(attemptId), token);
  } catch {
    /* sessionStorage unavailable: the console then asks the student to take over */
  }
}

/** Forget the tab's session token once the attempt is over. */
export function clearSessionToken(attemptId: string): void {
  try {
    sessionStorage.removeItem(sessionKey(attemptId));
  } catch {
    /* ignore */
  }
}

// --- remote implementation ------------------------------------------------------

export class RemoteApi implements ConsoleApi {
  readonly preview = false;
  constructor(readonly attemptId: string) {}

  private get base(): string {
    return `/api/student/attempts/${this.attemptId}`;
  }

  /** Writes always carry the session token; reads send it too so `session.is_current` is accurate. */
  private headers(): Record<string, string> {
    const token = getSessionToken(this.attemptId);
    return token ? { 'X-Attempt-Session': token } : {};
  }

  loadState() {
    return request<ConsoleState>(this.base, { headers: this.headers() });
  }

  clock() {
    return request<ClockResponse>(`${this.base}/clock`, { headers: this.headers() });
  }

  saveResponse(qkey: string, body: SaveBody) {
    return request<SaveResult>(`${this.base}/responses/${encodeURIComponent(qkey)}`, {
      method: 'PUT',
      body,
      headers: this.headers(),
    });
  }

  async navigate(qkey: string, opId: string) {
    await request(`${this.base}/navigate`, {
      method: 'POST',
      body: { question_key: qkey, op_id: opId },
      headers: this.headers(),
    });
  }

  async finishSection(sectionId: string) {
    await request(`${this.base}/finish-section`, {
      method: 'POST',
      body: { section_id: sectionId },
      headers: this.headers(),
    });
  }

  submit(opId: string) {
    return request(`${this.base}/submit`, { method: 'POST', body: { op_id: opId }, headers: this.headers() });
  }

  async takeover() {
    const res = await request<{ session_token: string }>(`${this.base}/takeover`, { method: 'POST', body: {} });
    setSessionToken(this.attemptId, res.session_token);
  }

  async sendEvents(events: TelemetryEvent[], keepalive = false) {
    await request(`${this.base}/events`, {
      method: 'POST',
      body: { events },
      headers: this.headers(),
      keepalive,
    });
  }

  reportVisibility(period: VisibilityPeriod) {
    return request<VisibilityResult>(`${this.base}/visibility`, {
      method: 'POST',
      body: period,
      headers: this.headers(),
    });
  }

  heartbeat(body: HeartbeatBody) {
    return request<HeartbeatResult>(`${this.base}/heartbeat`, { method: 'POST', body, headers: this.headers() });
  }

  async announcements() {
    const res = await request<{ announcements: Announcement[] }>(`${this.base}/announcements`, { headers: this.headers() });
    return res.announcements ?? [];
  }

  async selectSections(sectionIds: string[]) {
    await request(`${this.base}/select-sections`, { method: 'POST', body: { section_ids: sectionIds }, headers: this.headers() });
  }
}
