/**
 * Feature-local types for the authoring studio. They mirror the admin API
 * (`apps/exams/views.py`, `apps/questions/services.py::serialize_question`).
 * Marks are strings ("4", "-1/3"); times are UTC ISO strings.
 */
import type { ExamPolicies as BasePolicies, Issue, NumericRule, QuestionType, TimingMode } from '@/lib/types';

export type { Issue, NumericRule, QuestionType, TimingMode };

/** Exam policies including the V2 keys (docs/V2-CONTRACTS.md section 2). `src/lib` only knows the V1 ones. */
export type ExamPolicies = Omit<BasePolicies, 'navigation' | 'integrity' | 'warnings'> & {
  navigation: BasePolicies['navigation'] & { read_only_revisit?: boolean };
  integrity: BasePolicies['integrity'] & { fullscreen?: 'off' | 'prompt' | 'required' };
  warnings: BasePolicies['warnings'] & { milestones_minutes?: number[] };
  attempts?: { max_attempts: number | null; ranking: 'first' | 'latest' | 'highest'; cooldown_minutes: number };
  sections?: { early_finish: boolean; unused_time: 'forfeit' | 'carry_forward' };
  question_timer_seconds?: number | null;
  section_choice?: { choose: number; section_ids: string[] } | null;
};

/** Node policies stored in `SectionNode.settings`; only the keys a node overrides are present. */
export interface NodePolicies {
  shuffle?: boolean;
  navigation?: 'free' | 'sequential' | 'forward_only';
  read_only_revisit?: boolean;
  question_timer_seconds?: number;
  response_limit?: { count: number; mode: 'limit' | 'best_of' };
  pool?: { draw: number };
}

export type Difficulty = '' | 'easy' | 'medium' | 'hard';
export const DIFFICULTIES: { value: Difficulty; label: string }[] = [
  { value: '', label: 'Not set' },
  { value: 'easy', label: 'Easy' },
  { value: 'medium', label: 'Medium' },
  { value: 'hard', label: 'Hard' },
];

export interface PresetRef {
  key: string;
  version: number;
  name: string;
  strategy: string;
  ref: string;
}

export interface GradingOverview {
  min_score: string;
  max_score: string;
  max_score_display: string;
  marking_summary: string;
}

/** Brief question as embedded in the paper tree and bank list. */
export interface QuestionBrief {
  id: string;
  external_id: string;
  type: QuestionType;
  title: string;
  difficulty: Difficulty;
  topics: string[];
  estimated_time_seconds: number | null;
  preset: PresetRef | null;
  group_id: string | null;
  revision: number;
  is_archived: boolean;
  updated_at: string | null;
  snippet?: string;
  issues: Issue[];
  error_count: number;
  grading: GradingOverview | null;
}

export interface PassageGroupRef {
  id: string;
  title: string;
  content_md: string;
}

export interface Question extends QuestionBrief {
  content_md: string;
  definition: Record<string, unknown>;
  answer_key: Record<string, unknown>;
  solution_md: string;
  params_override: Record<string, unknown> | null;
  shuffle_options: boolean;
  group: PassageGroupRef | null;
  usage: { exam_id: string; exam_title: string; exam_status: string }[];
}

export interface PassageGroup extends PassageGroupRef {
  external_id: string;
  question_ids: string[];
  updated_at: string;
}

/** The fields an author edits; saved as a partial PATCH. */
export interface EditableFields {
  title: string;
  external_id: string;
  content_md: string;
  definition: Record<string, unknown>;
  answer_key: Record<string, unknown>;
  solution_md: string;
  /** `key@version` of the grading preset version, or null. */
  preset: string | null;
  params_override: Record<string, unknown> | null;
  difficulty: Difficulty;
  topics: string[];
  estimated_time_seconds: number | null;
  shuffle_options: boolean;
  group_id: string | null;
}

// --- Examinations ---------------------------------------------------------------------

export interface ExamCounts {
  questions?: number;
  attempts?: number;
  submitted?: number;
  in_progress?: number;
}

export interface Exam {
  id: string;
  title: string;
  description: string;
  instructions_md: string;
  template_key: string;
  status: 'draft' | 'published' | 'closed';
  timing_mode: TimingMode;
  duration_seconds: number | null;
  opens_at: string | null;
  closes_at: string | null;
  late_entry_seconds: number | null;
  latest_start_at: string | null;
  allow_shortened_attempts: boolean;
  sectional_timing: boolean;
  policies: ExamPolicies;
  hard_close?: boolean;
  published_version: { id: string; version: number; published_at: string | null; question_count: number | null; max_score: string | null } | null;
  published_at: string | null;
  draft_revision: number;
  created_at: string;
  updated_at: string;
  counts: ExamCounts;
}

export interface ExamTemplate {
  key: string;
  label: string;
  description: string;
  section_titles: string[];
  suggested_presets: Record<string, string>;
}

/** A template saved from one of the author's own examinations (`GET admin exam-templates`). */
export interface UserTemplate {
  id: string; // "user:<uuid>"
  key: string;
  label: string;
  name: string;
  description: string;
  built_in: false;
  section_titles: string[];
  timing_mode: TimingMode;
  created_by: string | null;
  created_at: string;
}

export interface Accommodation {
  id: string;
  exam_id: string;
  user: { id: string; username: string; display_name: string; email: string };
  extra_seconds: number;
  note: string;
  created_at: string;
  updated_at: string;
  running_attempt_id: string | null;
}

export interface TreeItem {
  item_id: string;
  pin_position: boolean;
  variant_key?: string;
  question: QuestionBrief;
}

export interface TreeNode {
  id: string;
  kind: 'section' | 'subsection';
  title: string;
  instructions_md: string;
  order: number;
  duration_seconds: number | null;
  settings: Record<string, unknown>;
  items: TreeItem[];
  subsections?: TreeNode[];
}

export interface Tree {
  exam_id: string;
  draft_revision: number;
  status: string;
  sections: TreeNode[];
}

// --- Summary ------------------------------------------------------------------------------

export interface ReportItemRef {
  item_id: string;
  question_id: string;
  external_id: string;
  number: number;
}

export interface SummaryIssue extends Issue {
  item_id?: string;
  item_ids?: string[];
  node_id?: string;
  group_id?: string;
}

export interface SummaryQuestionRow {
  item_id: string;
  question_id: string;
  number: number;
  title: string;
  external_id: string;
  type: QuestionType;
  preset_ref: string | null;
  max_score: string;
  max_score_display: string;
  marking_summary: string | null;
  has_answer_key: boolean;
  has_solution: boolean;
  error_count: number;
  warning_count: number;
  group_id: string | null;
  pin_position: boolean;
  min_score?: string | null;
  variant_key?: string;
  verification_status?: string;
}

export interface SummaryNode {
  id: string;
  kind: string;
  title: string;
  duration_seconds?: number | null;
  question_count: number;
  max_score: string;
  max_score_display: string;
  by_type: Record<string, number>;
  questions: SummaryQuestionRow[];
  subsections?: SummaryNode[];
}

export interface PaperReport {
  exam_id: string;
  draft_revision: number;
  totals: {
    sections: number;
    subsections: number;
    questions: number;
    max_score: string;
    max_score_display: string;
    by_type: Record<string, number>;
    missing_solutions: number;
    presets: { ref: string; name: string; count: number }[];
    min_score?: string | null;
    delivered?: { question_count: number; max_score: string };
  };
  sections: SummaryNode[];
  duplicates?: { hash: string; items: ReportItemRef[] }[];
  unverified?: (ReportItemRef & { status: string })[];
  missing_assets?: { asset_id: string; used_in: unknown[] }[];
  issues: SummaryIssue[];
  error_count: number;
  warning_count: number;
  can_publish: boolean;
}

// --- Grading catalogue ---------------------------------------------------------------------

export interface StrategyInfo {
  key: string;
  label: string;
  description: string;
  types: QuestionType[];
  params_schema: {
    properties?: Record<string, SchemaProperty>;
    required?: string[];
  };
  defaults: Record<string, unknown>;
}

export interface SchemaProperty {
  type?: string;
  anyOf?: { type?: string }[];
  title?: string;
  default?: unknown;
  $ref?: string;
  enum?: string[];
}

export interface PresetVersion {
  id: number;
  version: number;
  ref: string;
  strategy: string;
  params: Record<string, unknown>;
  summary: string;
  usage_count: number;
}

export interface Preset {
  key: string;
  name: string;
  description: string;
  is_builtin: boolean;
  archived: boolean;
  latest_version: number | null;
  versions: PresetVersion[];
}

export interface TruthRow {
  selected: string[];
  score: string;
  display_score: string;
  classification: string;
  explanation: string;
}

export interface ValidationResult {
  issues: Issue[];
  grading: GradingOverview | null;
  truth_table: { exhaustive: boolean; rows: TruthRow[] } | null;
}
