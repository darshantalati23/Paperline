/**
 * Feature-local types for the authoring studio. They mirror the admin API
 * (`apps/exams/views.py`, `apps/questions/services.py::serialize_question`).
 * Marks are strings ("4", "-1/3"); times are UTC ISO strings.
 */
import type { ExamPolicies, Issue, NumericRule, QuestionType, TimingMode } from '@/lib/types';

export type { Issue, NumericRule, QuestionType, TimingMode, ExamPolicies };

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

export interface TreeItem {
  item_id: string;
  pin_position: boolean;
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

export interface SummaryIssue extends Issue {
  item_id?: string;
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
  };
  sections: SummaryNode[];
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
