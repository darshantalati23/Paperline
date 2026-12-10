/**
 * Shared domain types mirroring docs/ARCHITECTURE.md.
 *
 * Feature modules may declare additional, feature-local response types next
 * to the code that uses them; the contracts every feature shares live here.
 * Numbers that represent marks are always strings ("4", "-1/3", "1.33").
 */

export type Role = 'student' | 'admin';

export interface User {
  id: number;
  username: string;
  email: string;
  display_name: string;
  role: Role;
}

// --- Questions (ARCHITECTURE §4) -------------------------------------------------

export type QuestionType =
  | 'mcq'
  | 'msq'
  | 'true_false'
  | 'numerical'
  | 'text'
  | 'matching'
  | 'ordering'
  | 'multi_numerical';

export const QUESTION_TYPE_LABELS: Record<QuestionType, string> = {
  mcq: 'Single choice (MCQ)',
  msq: 'Multiple select (MSQ)',
  true_false: 'True / False',
  numerical: 'Numerical answer',
  text: 'Short text',
  matching: 'Matching',
  ordering: 'Ordering',
  multi_numerical: 'Multiple numerical fields',
};

export interface ChoiceOption {
  id: string;
  content_md: string;
  /** Display label assigned per attempt (A, B, C …); absent in authoring data. */
  label?: string;
}

export interface NumericRule {
  type: 'exact' | 'range' | 'tolerance';
  value?: string;
  min?: string;
  max?: string;
  min_inclusive?: boolean;
  max_inclusive?: boolean;
  absolute?: string;
  relative?: string;
}

export interface McqDefinition { options: ChoiceOption[] }
export interface NumericalDefinition { unit?: string; integer_only?: boolean }
export interface TextDefinition { max_length?: number }
export interface MatchingDefinition { left: ChoiceOption[]; right: ChoiceOption[] }
export interface OrderingDefinition { items: ChoiceOption[] }
export interface MultiNumericalDefinition { fields: { id: string; label: string; unit?: string }[] }

export type QuestionDefinition =
  | McqDefinition
  | NumericalDefinition
  | TextDefinition
  | MatchingDefinition
  | OrderingDefinition
  | MultiNumericalDefinition
  | Record<string, never>;

/** Student response payloads; `null` means "no answer". */
export type ResponsePayload =
  | { selected: string }
  | { selected: string[] }
  | { value: boolean }
  | { value: string }
  | { pairs: Record<string, string> }
  | { order: string[] }
  | { values: Record<string, string> }
  | null;

export interface Issue {
  level: 'error' | 'warning';
  code: string;
  message: string;
  path?: string;
  question_id?: string;
  item_id?: string;
  node_id?: string;
}

// --- Examination policies (ARCHITECTURE §6) -------------------------------------

export type TimingMode = 'untimed' | 'global' | 'window' | 'individual';
export type NavigationMode = 'free' | 'sequential_sections' | 'forward_only';

export interface ExamPolicies {
  navigation: { mode: NavigationMode; lock_on_commit: boolean };
  shuffle: { sections: boolean; subsections: boolean; questions: boolean; options: boolean };
  integrity: { tab_switch_limit: number; on_exceed: 'log' | 'auto_submit'; debounce_ms: number };
  warnings: { halfway: boolean; final_minutes: number };
  calculator: 'none' | 'basic' | 'scientific';
}

export interface SnapshotTiming {
  mode: TimingMode;
  duration_seconds: number | null;
  opens_at: string | null;
  closes_at: string | null;
  late_entry_seconds: number | null;
  latest_start_at: string | null;
  allow_shortened_attempts: boolean;
  sectional_timing: boolean;
  effective_duration_seconds?: number | null;
  start_from?: string | null;
  start_until?: string | null;
  ends_at?: string | null;
}

// --- Attempt console contract (ARCHITECTURE §8) ----------------------------------

export type SectionState = 'active' | 'locked' | 'upcoming' | 'finished';

export interface PaperSubsection {
  id: string;
  title: string;
  instructions_md: string;
  question_keys: string[];
}

export interface PaperSection {
  id: string;
  title: string;
  instructions_md: string;
  duration_seconds?: number | null;
  window?: { starts_at: string; ends_at: string } | null;
  state?: SectionState;
  question_keys: string[];
  subsections: PaperSubsection[];
}

export interface PaperQuestion {
  key: string;
  number: number;
  type: QuestionType;
  content_md: string;
  definition: QuestionDefinition;
  marking_summary: string;
  max_score: string;
  min_score?: string;
  group_id: string | null;
  section_id: string;
  subsection_id: string | null;
}

export interface PaperGroup {
  id: string;
  title: string;
  content_md: string;
}

export interface Paper {
  sections: PaperSection[];
  sequence: string[];
  questions: Record<string, PaperQuestion>;
  groups: Record<string, PaperGroup>;
}

export interface SavedResponse {
  payload: ResponsePayload;
  marked_for_review: boolean;
  visited: boolean;
  locked: boolean;
  revision: number;
}

export interface AttemptSummary {
  id: string;
  status: 'in_progress' | 'submitted';
  started_at: string;
  deadline_at: string | null;
  submitted_at: string | null;
  submit_reason: string;
  receipt_code: string;
  violation_count: number;
}

export interface ConsoleState {
  preview?: boolean;
  server_now: string;
  attempt: AttemptSummary;
  exam: {
    id: string;
    title: string;
    instructions_md: string;
    policies: ExamPolicies;
    timing: SnapshotTiming;
  };
  paper: Paper;
  responses: Record<string, SavedResponse>;
  nav: {
    current_question: string | null;
    furthest_index: number;
    finished_sections: string[];
    accessible_question_keys: string[];
  };
  session?: { is_current: boolean };
  integrity?: { tab_switch_limit: number; on_exceed: 'log' | 'auto_submit'; debounce_ms: number; violation_count: number };
}
