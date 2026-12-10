/** Console-local types (the shared contract types live in `@/lib/types`). */
import type { ConsoleState, ResponsePayload, SavedResponse } from '@/lib/types';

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
  /** Writes are held (invigilator pause): edits stay queued and are sent after the resume. */
  held?: boolean;
}

export interface ClockResponse {
  server_now: string;
  deadline_at: string | null;
  status: 'in_progress' | 'submitted' | string;
  section_windows?: unknown;
  current_section_id?: string | null;
  /** section id -> active | locked | upcoming | finished | choice_pending | not_selected. */
  section_states?: Record<string, string>;
  paused?: boolean;
  paused_at?: string | null;
  extra_seconds?: number;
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
  kind: TelemetryKind;
  question_key?: string;
  client_ts: string;
  payload?: Record<string, unknown>;
}

export type TelemetryKind =
  | 'client_offline'
  | 'client_online'
  | 'instructions_opened'
  | 'instructions_closed'
  | 'calculator_opened'
  | 'calculator_closed'
  | 'focus_lost'
  | 'focus_gained'
  | 'fullscreen_exit'
  | 'fullscreen_enter'
  | 'announcement_seen';

// --- Exam engine V2 additions to the console state (docs/api/live-exams.md "Exam engine V2") -------------
// `@/lib/types` is owned elsewhere; everything V2 is optional so older payloads and the admin preview work.

export interface ResponseLimitBlock {
  count: number;
  mode: 'limit' | 'best_of';
  answered?: number;
}

export interface NodePolicyBlock {
  navigation?: string;
  navigation_source?: string;
  read_only_revisit?: boolean;
  question_timer_seconds?: number | null;
  shuffle_questions?: boolean;
  response_limit?: ResponseLimitBlock | null;
}

export interface QuestionTimerInfo {
  limit_seconds: number;
  used_seconds: number;
  remaining_seconds: number;
  expired: boolean;
}

export interface ChoiceInfo {
  choose: number;
  sections: Array<{ id: string; title: string }>;
  selected: string[] | null;
  pending: boolean;
}

export interface WarningMilestone {
  kind: 'halfway' | 'final' | 'final_minute' | 'milestone';
  minutes_remaining: number;
  at: string;
}

export interface Announcement {
  id: string | number;
  message: string;
  created_at: string;
  seen?: boolean;
}

export interface HeartbeatBody {
  visible: boolean;
  focused: boolean;
  question_key: string | null;
  client_ts: string;
}

export interface HeartbeatResult {
  ok?: boolean;
  next_in_seconds?: number;
  announcements?: Announcement[];
}

/** The console state as the V2 server sends it (extras are optional). */
export type ConsoleView = ConsoleState & {
  attempt: ConsoleState['attempt'] & {
    number?: number;
    extra_seconds?: number;
    paused?: boolean;
    paused_at?: string | null;
    paused_total_seconds?: number;
  };
  nav: ConsoleState['nav'] & { read_only_question_keys?: string[] };
  exam: Omit<ConsoleState['exam'], 'policies'> & {
    policies: ConsoleState['exam']['policies'] & {
      warnings: ConsoleState['exam']['policies']['warnings'] & { milestones_minutes?: number[] };
      integrity: ConsoleState['exam']['policies']['integrity'] & { fullscreen?: 'off' | 'prompt' | 'required' | 'log' };
    };
  };
  question_timers?: Record<string, QuestionTimerInfo>;
  response_limits?: Array<{ node_id: string; count: number; mode: 'limit' | 'best_of'; answered: number }>;
  choice?: ChoiceInfo | null;
  warnings?: { milestones?: WarningMilestone[] };
};
