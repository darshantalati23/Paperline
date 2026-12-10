/**
 * Admin preview backend: loads the preview snapshot once and then simulates
 * the attempt API in memory. Nothing is ever sent to attempt endpoints and
 * nothing survives a reload. The simulation enforces the same policies the
 * server would (locked answers, forward-only, sequential sections) so an
 * administrator can feel how the exam behaves.
 *
 * Limitations (reported to the lead): section *timers* are not simulated in
 * preview because the preview snapshot carries no section windows; with
 * sectional timing, "finish section" simply advances to the next section.
 */
import { ApiError, request } from '@/lib/api';
import type { ConsoleState, ResponsePayload, SavedResponse } from '@/lib/types';
import type { Announcement, ClockResponse, HeartbeatBody, HeartbeatResult, SaveBody, SaveResult, TelemetryEvent, VisibilityPeriod, VisibilityResult } from '../types';
import type { ConsoleApi } from './consoleApi';

export class PreviewApi implements ConsoleApi {
  readonly preview = true;
  readonly attemptId = 'preview';
  private base: ConsoleState | null = null;
  private responses: Record<string, SavedResponse> = {};
  private finished: string[] = [];
  private current: string | null = null;
  private furthest = 0;
  private deadlineMs: number | null = null;

  constructor(private readonly examId: string) {}

  async loadState(): Promise<ConsoleState> {
    if (!this.base) {
      const s = await request<ConsoleState>(`/api/admin/exams/${this.examId}/preview`);
      this.base = s;
      this.responses = JSON.parse(JSON.stringify(s.responses ?? {}));
      this.current = s.nav.current_question ?? s.paper.sequence[0] ?? null;
      this.furthest = s.nav.furthest_index ?? 0;
      this.finished = [...(s.nav.finished_sections ?? [])];
      const remaining = s.attempt.deadline_at ? Date.parse(s.attempt.deadline_at) - Date.parse(s.server_now) : null;
      this.deadlineMs = remaining === null ? null : Date.now() + remaining;
    }
    return this.compose();
  }

  private get sequentialLike(): boolean {
    const b = this.base!;
    return b.exam.policies.navigation.mode === 'sequential_sections' || !!b.exam.timing.sectional_timing;
  }

  private sectionState(index: number): 'active' | 'locked' | 'upcoming' | 'finished' {
    const sections = this.base!.paper.sections;
    if (!this.sequentialLike) return 'active';
    const activeIdx = sections.findIndex((s) => !this.finished.includes(s.id));
    if (this.finished.includes(sections[index].id)) return 'finished';
    return index === activeIdx ? 'active' : 'upcoming';
  }

  private accessibleKeys(): string[] {
    const b = this.base!;
    const active = new Set(b.paper.sections.filter((_, i) => this.sectionState(i) === 'active').map((s) => s.id));
    return b.paper.sequence.filter((k) => active.has(b.paper.questions[k].section_id));
  }

  private compose(): ConsoleState {
    const b = this.base!;
    const sections = b.paper.sections.map((s, i) => ({ ...s, state: this.sectionState(i) }));
    return {
      ...b,
      server_now: new Date().toISOString(),
      attempt: { ...b.attempt, deadline_at: this.deadlineMs === null ? null : new Date(this.deadlineMs).toISOString() },
      paper: { ...b.paper, sections },
      responses: JSON.parse(JSON.stringify(this.responses)),
      nav: {
        current_question: this.current,
        furthest_index: this.furthest,
        finished_sections: [...this.finished],
        accessible_question_keys: this.accessibleKeys(),
      },
      session: { is_current: true },
    };
  }

  async clock(): Promise<ClockResponse> {
    return {
      server_now: new Date().toISOString(),
      deadline_at: this.deadlineMs === null ? null : new Date(this.deadlineMs).toISOString(),
      status: 'in_progress',
    };
  }

  private response(qkey: string): SavedResponse {
    return (this.responses[qkey] ??= { payload: null, marked_for_review: false, visited: false, locked: false, revision: 0 });
  }

  async saveResponse(qkey: string, body: SaveBody): Promise<SaveResult> {
    const b = this.base!;
    const q = b.paper.questions[qkey];
    if (!q) throw new ApiError(404, { code: 'not_found', message: 'Unknown question.' });
    const r = this.response(qkey);
    if (r.locked) throw new ApiError(403, { code: 'question_locked', message: 'This answer is locked and can no longer be changed.' });
    if (!this.accessibleKeys().includes(qkey)) throw new ApiError(403, { code: 'section_locked', message: 'This section is no longer available.' });
    if (b.exam.policies.navigation.mode === 'forward_only' && b.paper.sequence.indexOf(qkey) < this.furthest) {
      throw new ApiError(403, { code: 'navigation_forbidden', message: 'You cannot return to earlier questions in this exam.' });
    }
    r.payload = body.payload as ResponsePayload;
    r.marked_for_review = body.marked_for_review;
    r.revision += 1;
    r.visited = true;
    if (body.commit && b.exam.policies.navigation.lock_on_commit) r.locked = true;
    return { revision: r.revision, payload: r.payload, marked_for_review: r.marked_for_review, locked: r.locked, saved_at: new Date().toISOString() };
  }

  async navigate(qkey: string): Promise<void> {
    const b = this.base!;
    if (!this.accessibleKeys().includes(qkey)) throw new ApiError(403, { code: 'navigation_forbidden', message: 'That question is not available.' });
    const idx = b.paper.sequence.indexOf(qkey);
    if (b.exam.policies.navigation.mode === 'forward_only' && idx < this.furthest) {
      throw new ApiError(403, { code: 'navigation_forbidden', message: 'You cannot return to earlier questions in this exam.' });
    }
    this.current = qkey;
    this.furthest = Math.max(this.furthest, idx);
    this.response(qkey).visited = true;
  }

  async finishSection(sectionId: string): Promise<void> {
    if (!this.finished.includes(sectionId)) this.finished.push(sectionId);
    const keys = this.accessibleKeys();
    if (keys.length && (!this.current || !keys.includes(this.current))) {
      this.current = keys[0];
      this.furthest = Math.max(this.furthest, this.base!.paper.sequence.indexOf(keys[0]));
    }
  }

  async submit(): Promise<unknown> {
    return { preview: true };
  }

  async takeover(): Promise<void> {}
  async sendEvents(_events: TelemetryEvent[]): Promise<void> {}
  async reportVisibility(_p: VisibilityPeriod): Promise<VisibilityResult | null> {
    return null;
  }
  async heartbeat(_b: HeartbeatBody): Promise<HeartbeatResult> {
    return { ok: true, announcements: [] };
  }
  async announcements(): Promise<Announcement[]> {
    return [];
  }
  async selectSections(_ids: string[]): Promise<void> {}
}
