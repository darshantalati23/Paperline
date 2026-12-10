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
  hard_close?: boolean;
  closes_at?: string | null;
  opens_at?: string | null;
  duration_seconds?: number | null;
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
  // V2 additions (optional so older payloads still type-check)
  current_question?: string | null;
  number?: number;
  extra_seconds?: number;
  paused?: boolean;
  connection?: ConnectionInfo;
  last_heartbeat_at?: string | null;
  grading?: { status: 'pending' | 'graded' | 'error' } | null;
}

export type ConnectionState = 'online' | 'idle' | 'offline' | 'unknown';
export interface ConnectionInfo {
  state: ConnectionState;
  last_heartbeat_at: string | null;
  heartbeat_age_seconds: number | null;
  visible: boolean | null;
  focused: boolean | null;
}

export interface MonitorData {
  server_now: string;
  exam: { id: string; title: string; status: string; closed_at: string | null; question_count: number };
  counts: { attempts: number; in_progress: number; submitted: number; with_violations: number };
  counts_unfiltered?: {
    attempts: number;
    in_progress: number;
    with_violations: number;
    grading_issues: number;
    by_connection: Record<ConnectionState, number>;
  };
  filter?: string[];
  attempts: MonitorRow[];
}

export interface AttemptTiming {
  attempt_id: string;
  status: string;
  number: number;
  started_at: string;
  deadline_at: string | null;
  extra_seconds: number;
  paused: boolean;
  paused_at: string | null;
  paused_total_seconds: number;
  section_windows?: unknown;
  adjustments: { kind: 'attempt_paused' | 'attempt_unpaused' | 'deadline_adjusted'; at: string; [k: string]: unknown }[];
}

export interface Announcement {
  id: string;
  message: string;
  created_at: string;
  created_by?: string | null;
}

export type IncidentKind = 'violation' | 'focus' | 'fullscreen' | 'offline' | 'limit';
export interface IncidentItem {
  kind: IncidentKind;
  type: string;
  at: string;
  duration_seconds: number | null;
  question_key: string;
  detail?: unknown;
}
export interface IncidentAttempt {
  attempt_id: string;
  student: { id: number; username: string; display_name: string };
  status: string;
  violation_count: number;
  counts: Record<IncidentKind, number>;
  incidents?: IncidentItem[];
  items?: IncidentItem[];
}
export interface IncidentsData {
  exam: { id: string; title: string };
  note: string;
  totals: Record<IncidentKind, number>;
  attempts: IncidentAttempt[];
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
  // V2
  attempt_number?: number;
  counts_for_ranking?: boolean;
  grade_revision?: number | { number: number } | null;
}

export interface GradeRunBrief {
  id: string;
  number: number;
  kind: 'initial' | 'retry' | 'regrade';
  reason: string;
  actor: string | null;
  created_at: string;
  status: string;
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
    ranking_policy?: 'first' | 'latest' | 'highest';
    attempts_total?: number;
  };
  grading_issues?: { error: number; pending: number; total: number };
  grade_run?: GradeRunBrief | null;
  distribution: { from: Num; to: Num; count: number }[];
  rows: ResultRow[];
}

export type ReleaseFlag = 'scores' | 'breakdown' | 'responses' | 'answers' | 'solutions' | 'ranks' | 'cohort';
export type ReleaseMode = 'manual' | 'after_close' | 'scheduled';
export interface ReleasePolicy {
  mode: ReleaseMode;
  release_at: string | null;
  flags: Record<ReleaseFlag, boolean>;
  effective: Record<ReleaseFlag, boolean>;
  released_at: Partial<Record<ReleaseFlag, string>>;
  pending: ReleaseFlag[];
  blocked: string | { code?: string; message?: string; reason?: string } | null;
}
export interface ReleaseState {
  scores_released: boolean;
  solutions_released: boolean;
  scores_released_at: string | null;
  solutions_released_at: string | null;
  policy?: ReleasePolicy;
}
export interface ReleaseBody {
  flags?: Partial<Record<ReleaseFlag, boolean>>;
  mode?: ReleaseMode;
  release_at?: string | null;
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

// --- Grading, regrades and appeals ---------------------------------------------------------------

export interface GradingIssues {
  exam_id: string;
  counts: { graded: number; error: number; pending: number; total: number; problems: number };
  attempts: {
    attempt_id: string;
    student: { id?: number; username?: string; display_name?: string } | string;
    status: 'error' | 'pending' | 'stale';
    errors: { question_key: string; error_class: string; message: string }[];
    updated_at: string | null;
  }[];
}

export interface RetryResult {
  run: GradeRunBrief | null;
  retried: number;
  fixed: number;
  still_error: number;
  attempts?: unknown[];
}

export type AdjustmentKind =
  | 'replace_key' | 'accept_answers' | 'numeric_tolerance' | 'award_full' | 'drop' | 'marking_params' | 'reset';

export interface Adjustment {
  kind: AdjustmentKind;
  question_key: string;
  [field: string]: unknown;
}

export interface GradeRunFull extends GradeRunBrief {
  adjustments: Adjustment[];
  summary: Record<string, unknown> | null;
  attempts: number | null;
}

export interface GradeRuns {
  current_run: GradeRunBrief | null;
  effective_adjustments: Adjustment[];
  grading: GradingIssues['counts'];
  runs: GradeRunFull[];
}

export interface AttemptGradeHistory {
  attempt_id: string;
  current_run: { run_id: string; number: number; kind: string; at: string } | null;
  revisions: {
    run: number;
    kind: string;
    reason: string;
    created_at: string;
    status: string;
    total: string | null;
    max: string | null;
    questions: { question_key: string; status: string; counted: boolean; score: string | null; max: string | null; classification: string }[];
  }[];
}

export interface RegradeRow {
  attempt_id: string;
  attempt_number: number;
  student: { id: number; username: string; display_name: string };
  counts_for_ranking: boolean;
  status: string;
  old: { total: Num | null; max: Num | null; rank: number | null };
  new: { total: Num | null; max: Num | null; rank: number | null };
  delta: Num | null;
  max_changed: boolean;
  rank_change: number | null;
  changed: boolean;
  classification_changes: {
    question_key: string;
    old: { classification: string; score: string };
    new: { classification: string; score: string; counted?: boolean };
  }[];
  errors: unknown[];
}

export interface RegradePreview {
  exam_id: string;
  base_run: GradeRunBrief;
  adjustments: Adjustment[];
  preview_token: string;
  summary: {
    attempts: number;
    changed: number;
    unchanged: number;
    errors: number;
    max_changed: number;
    rank_changed: number;
    gained: number;
    lost: number;
    total_delta: Num;
    questions: Record<string, { attempts_changed: number; classification_moves: Record<string, number> }>;
  };
  rows: RegradeRow[];
}

export type AppealStatus = 'open' | 'under_review' | 'accepted' | 'rejected' | 'resolved';
export interface Appeal {
  id: string;
  attempt_id: string;
  question_key: string;
  question_title?: string;
  category: string;
  message: string;
  status: AppealStatus;
  admin_response: string;
  regrade_run: number | null;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
  resolved_by?: string | null;
  student?: { id: number; username: string; display_name: string };
}
export interface AppealList {
  counts: Record<AppealStatus, number>;
  appeals: Appeal[];
}

/** Admin question detail (only the parts the regrade builder reads). */
export interface QuestionDetail {
  id: string;
  type: QuestionType;
  title: string;
  content_md?: string;
  definition: Record<string, unknown> & { options?: { id: string; content_md: string; label?: string }[] };
  answer_key: Record<string, unknown>;
}

// --- Analytics -------------------------------------------------------------------------------

export interface MarkNum extends Num {
  value: number;
}
export interface Ratio {
  ratio: string;
  percent: string;
  value: number;
}
export interface AnalyticsSummary {
  exam: { id: string; title: string; status: string };
  participants: number;
  excluded_grading_errors: number;
  population: string;
  definitions: Record<string, string>;
  scores: {
    n: number;
    mean: MarkNum | null;
    median: MarkNum | null;
    sd: number | null;
    sd_definition?: string;
    lowest: MarkNum | null;
    highest: MarkNum | null;
    max_attainable_largest: MarkNum | null;
    same_maximum_for_all: boolean;
    distribution: { from: MarkNum; to: MarkNum; count: number }[];
  };
  pass?: { pass_mark: MarkNum; passed: number; n: number; pass_rate: Ratio | null; definition: string } | null;
  sections: {
    id: string;
    title: string;
    participants: number;
    mean_marks: MarkNum | null;
    mean_max: MarkNum | null;
    mean_marks_ratio: Ratio | null;
    strict_accuracy: Ratio | null;
  }[];
}

export interface ItemRow {
  key: string;
  title: string;
  type: QuestionType;
  section_id: string;
  difficulty: string;
  topics: string[];
  delivered: number;
  of_participants: number;
  not_delivered: number;
  grading_errors: number;
  dropped: number;
  not_counted: number;
  attempted: number;
  omitted: number;
  attempt_rate: Ratio | null;
  omission_rate: Ratio | null;
  facility: number | null;
  mean_score_ratio: number | null;
  full_credit_rate: Ratio | null;
  partial_credit_rate: Ratio | null;
  incorrect_rate: Ratio | null;
  negative_score_rate: Ratio | null;
  discrimination: { value: number | null; n: number; available: boolean; reason?: string };
  viewing_time: { n: number; median_seconds: number | null; p90_seconds: number | null; source: string };
  flags: { code: string; message: string }[];
  response_distribution?: {
    options?: { id: string; label: string; is_correct: boolean; selected: number }[];
    combinations?: { selection: string; count: number }[];
    omitted?: number;
    n_numeric?: number;
    bins?: { from: number; to: number; count: number }[];
  };
}
export interface ItemAnalysis {
  exam: { id: string; title: string };
  participants: number;
  excluded_grading_errors: number;
  thresholds: Record<string, number>;
  definitions: Record<string, string>;
  reliability: { available: boolean; n?: number; reason?: string; alpha?: number; method?: string; items?: number };
  items: ItemRow[];
}
