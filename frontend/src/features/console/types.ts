/** Console-local types (the shared contract types live in `@/lib/types`). */
import type { ResponsePayload, SavedResponse } from '@/lib/types';

/** What the student sees/edits for one question, merged from server + local edits. */
export interface LocalResponse {
  payload: ResponsePayload;
  marked: boolean;
  visited: boolean;
  locked: boolean;
  /** True while the latest local edit has not been confirmed by the server. */
  unsynced: boolean;
}

export const EMPTY_RESPONSE: SavedResponse = {
  payload: null,
  marked_for_review: false,
  visited: false,
  locked: false,
  revision: 0,
};

/** Palette state, derived from independent properties (see logic/questionState). */
export type QuestionStateName =
  | 'not_visited'
  | 'not_answered'
  | 'answered'
  | 'marked'
  | 'answered_marked';

export type SaveStatus = 'saved' | 'saving' | 'offline' | 'failed';

export interface SaveStatusInfo {
  status: SaveStatus;
  /** Number of questions with edits that the server has not confirmed. */
  unsynced: number;
  /** Writes are halted (session superseded or attempt closed). */
  halted: boolean;
}

export interface ClockResponse {
  server_now: string;
  deadline_at: string | null;
  status: 'in_progress' | 'submitted' | string;
  section_windows?: unknown;
  current_section_id?: string | null;
  /** section id -> active | locked | upcoming | finished (what the server reports today). */
  section_states?: Record<string, string>;
}

export interface SaveBody {
  payload: ResponsePayload;
  marked_for_review: boolean;
  base_revision: number;
  op_id: string;
  commit: boolean;
}

export interface SaveResult {
  revision: number;
  payload: ResponsePayload;
  marked_for_review: boolean;
  locked: boolean;
  saved_at?: string;
}

export interface VisibilityPeriod {
  period_id: string;
  hidden_at: string;
  visible_at: string;
  duration_ms: number;
}

export interface VisibilityResult {
  violation_count: number;
  limit: number;
  action: string;
}

export interface TelemetryEvent {
  id: string;
  kind: 'client_offline' | 'client_online' | 'instructions_opened' | 'calculator_opened';
  question_key?: string;
  client_ts: string;
  payload?: Record<string, unknown>;
}
