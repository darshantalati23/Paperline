/** Response shapes of the operations endpoints (see docs/GRADING.md, docs/api/imports.md, docs/api/live-exams.md). */
import type { Issue, QuestionType } from '@/lib/types';

// --- Grading --------------------------------------------------------------------------------

export type JsonSchema = {
  type?: string | string[];
  title?: string;
  enum?: string[];
  default?: unknown;
  properties?: Record<string, JsonSchema>;
  required?: string[];
  anyOf?: JsonSchema[];
  additionalProperties?: boolean | JsonSchema;
  items?: JsonSchema;
  $ref?: string;
  const?: string;
};

export interface StrategyInfo {
  key: string;
  label: string;
  description: string;
  types: QuestionType[];
  params_schema: JsonSchema;
  defaults: Record<string, unknown>;
}

export type Params = Record<string, unknown>;

export interface PresetVersion {
  id: number;
  version: number;
  ref: string;
  strategy: string;
  params: Params;
  notes: string;
  summary: string;
  usage_count: number;
  created_at: string;
}

export interface Preset {
  key: string;
  name: string;
  description: string;
  is_builtin: boolean;
  archived: boolean;
  created_at: string;
  latest_version: number | null;
  usage_count: number;
  versions: PresetVersion[];
}

export interface TruthRow {
  selected: string[];
  score: string;
  display_score?: string;
  classification: string;
  explanation: string;
}

export interface ValidationResult {
  issues: Issue[];
  bounds: { min: string; max: string; display_min: string; display_max: string } | null;
  summary: string;
  truth_table: { exhaustive: boolean; rows: TruthRow[] } | null;
}

export interface SampleQuestion {
  type: 'msq' | 'mcq';
  options: string[];
  correct: string[];
}

// --- Imports --------------------------------------------------------------------------------

export type JobStatus = 'valid' | 'invalid' | 'committed' | 'discarded';

export interface Finding {
  path?: string;
  code: string;
  message: string;
  question_id?: string;
  field?: string;
}

export interface QuestionEntry {
  kind: 'question';
  id: string;
  title: string;
  type: QuestionType;
  preset?: string;
  order: number;
  has_solution?: boolean;
  path?: string;
  duplicate: boolean;
}

export interface GroupEntry {
  kind: 'group';
  id: string;
  title: string;
  order: number;
  path?: string;
  questions: QuestionEntry[];
}

export type Entry = QuestionEntry | GroupEntry;

export interface TreeNode {
  id: string;
  kind: 'section' | 'subsection';
  title: string;
  order: number;
  path?: string;
  entries: Entry[];
  subsections?: TreeNode[];
}

export interface Duplicate {
  question_id: string;
  title: string;
  type: QuestionType;
  existing: {
    id: string;
    external_id: string;
    title: string;
    type: QuestionType;
    revision: number;
    is_archived: boolean;
    preset?: string | null;
    same_type: boolean;
  };
}

export interface PresetStatus {
  ref: string;
  name: string;
  strategy: string;
  params: Params;
  status: 'new' | 'identical' | 'conflict' | 'version_missing';
  existing?: { name?: string; strategy?: string; params?: Params } | null;
  needs_resolution: boolean;
}

export interface ImportJob {
  id: string;
  status: JobStatus;
  original_filename: string;
  size_bytes: number;
  sha256: string;
  format_version: string;
  created_at: string;
  created_by: string;
  summary: {
    sections?: number;
    subsections?: number;
    groups?: number;
    questions?: number;
    by_type?: Record<string, number>;
    assets?: number;
    presets_new?: number;
    presets_conflicting?: number;
  };
  error_count: number;
  warning_count: number;
  committed_at: string | null;
  committed_exam_id: string | null;
  report?: { errors: Finding[]; warnings: Finding[] };
  tree?: { exam?: { title?: string; description?: string }; sections: TreeNode[] } | null;
  conflicts?: { duplicates: Duplicate[]; presets: PresetStatus[] };
}

export interface CommitResult {
  job_id: string;
  mode: 'new_exam' | 'merge';
  exam_id: string;
  created_exam: boolean;
  counts: Record<string, number>;
  paper: { error_count: number; warning_count: number; can_publish: boolean };
}

// --- Exams (subset used here) --------------------------------------------------------------

export interface ExamBrief {
  id: string;
  title: string;
  status: 'draft' | 'published' | 'closed';
  policies?: { integrity?: { tab_switch_limit: number } };
  scores_released_at: string | null;
  solutions_released_at: string | null;
  closed_at: string | null;
  counts?: Record<string, number>;
}

export interface TargetItem {
  item_id: string;
  question: { id: string; title: string; type: QuestionType; external_id?: string };
}

export interface TargetNode {
  id: string;
  kind: 'section' | 'subsection';
  title: string;
  items: TargetItem[];
  subsections?: TargetNode[];
}

export interface TargetTree {
  exam_id: string;
  status: string;
  sections: TargetNode[];
}

// --- Monitor ---------------------------------------------------------------------------------

export interface MonitorRow {
  attempt_id: string;
  student: { id: number; username: string; display_name: string };
  status: 'in_progress' | 'submitted';
  started_at: string | null;
  deadline_at: string | null;
  submitted_at: string | null;
  submit_reason: string;
  answered: number;
  total_questions: number;
  marked_for_review: number;
  current_section: { id: string; title: string } | null;
  last_activity_at: string | null;
  violation_count: number;
}

export interface MonitorData {
  server_now: string;
  exam: { id: string; title: string; status: string; closed_at: string | null; question_count: number };
  counts: { attempts: number; in_progress: number; submitted: number; with_violations: number };
  attempts: MonitorRow[];
}

export interface AttemptEvent {
  id: number | string;
  kind: string;
  question_key: string;
  section_id: string;
  payload: Record<string, unknown>;
  client_ts: string | null;
  server_ts: string;
}

// --- Results ---------------------------------------------------------------------------------

export interface Num {
  exact: string;
  display: string;
}

export interface ResultRow {
  rank: number;
  attempt_id: string;
  student: { id: number; username: string; display_name: string };
  score: Num;
  max_score: Num;
  counts: { correct: number; partial: number; incorrect: number; unanswered: number };
  attempted: number;
  accuracy: { ratio: string; percent: string } | null;
  submitted_at: string;
  submit_reason: string;
  duration_seconds: number;
  violation_count: number;
}

export interface ExamResults {
  exam: { id: string; title: string; status: string; max_score: Num };
  summary: {
    n: number;
    mean: Num | null;
    median: Num | null;
    highest: Num | null;
    lowest: Num | null;
    std_dev: string | null;
    in_progress: number;
    small_cohort: boolean;
  };
  distribution: { from: Num; to: Num; count: number }[];
  rows: ResultRow[];
}

export interface ReleaseState {
  scores_released: boolean;
  solutions_released: boolean;
  scores_released_at: string | null;
  solutions_released_at: string | null;
}

export interface AttemptQuestion {
  key: string;
  number: number;
  type: QuestionType;
  title: string;
  content_md: string;
  definition: { options?: { id: string; label?: string; content_md: string }[] } & Record<string, unknown>;
  response: { payload: unknown; marked_for_review: boolean };
  score: Num;
  max_score: Num;
  classification: string;
  explanation: string;
  time_spent_seconds: number;
  answer_key?: unknown;
  solution_md?: string;
  correct_option_labels?: string[];
}

export interface AttemptResult {
  attempt: { id: string; exam_title: string; started_at: string; submitted_at: string | null; submit_reason: string; duration_seconds: number | null };
  student: { id: number; username: string; display_name: string };
  score: { total: Num; max: Num };
  counts: { correct: number; partial: number; incorrect: number; unanswered: number; attempted: number; total: number };
  accuracy: { value: { ratio: string; percent: string } | null };
  negative_marks_lost: Num;
  violation_count: number;
  sections: { id: string; title: string; marks?: Num; max_marks?: Num; counts?: Record<string, number> }[];
  questions: AttemptQuestion[];
}
