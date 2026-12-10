/**
 * Response shapes of `/api/student/analytics/*` and the V2 appeals endpoints
 * (docs/v2/analytics.md, docs/v2/results.md). Marks are `{exact, display, value}`,
 * ratios are `{ratio, percent, value}`; everything the release flags withhold is
 * simply absent, so most blocks are optional.
 */
import type { Classification } from './api';

export interface Marks {
  exact: string;
  display: string;
  value: number;
}

export interface RatioV {
  ratio: string;
  percent: string;
  value: number;
}

export interface AttemptBlock {
  id: string;
  exam_id: string;
  exam_title: string;
  number: number;
  started_at: string;
  submitted_at: string | null;
  submit_reason: string;
}

export interface Flags {
  scores: boolean;
  breakdown: boolean;
  responses: boolean;
  answers: boolean;
  solutions: boolean;
  ranks: boolean;
  cohort: boolean;
}

export type Telemetry = 'full' | 'partial' | 'legacy';

export interface WithRatio {
  value: RatioV | null;
  definition: string;
}

export interface Overview {
  attempt: AttemptBlock;
  flags: Flags;
  score: { marks: Marks; max_attainable: Marks; percent_of_max: RatioV | null; definition: string };
  grading_incomplete: boolean;
  withheld?: string[];
  counts?: {
    total_questions: number;
    attempted: number;
    visited: number;
    skipped: number;
    unvisited: number;
    correct: number;
    partial: number;
    incorrect: number;
    unanswered: number;
    definitions: Record<string, string>;
  };
  strict_accuracy?: WithRatio;
  partial_credit?: {
    partial_questions: number;
    marks_from_partial: Marks;
    any_credit_rate: WithRatio;
    partial_share_of_positive_marks: WithRatio;
    marks_efficiency: WithRatio;
  };
  negative_marking?: {
    negatively_marked_questions: number;
    marks_lost: Marks;
    gross_positive_marks: Marks;
    definition: string;
  };
  pace?: {
    marks_per_minute: { value: number | null; definition: string };
    active_minutes: number;
    viewing_seconds: number;
    telemetry: Telemetry;
  };
}

export interface Visit {
  question_key: string;
  section_id: string;
  visit: number;
  start: string;
  end: string;
  offset_seconds: number;
  foreground_seconds: number;
  viewing_seconds: number;
  hidden_seconds: number;
  offline_seconds: number;
  overlay_seconds: number;
  ended_by: string;
  capped: boolean;
}

export interface Transition {
  at_offset_seconds: number;
  from_question: string | null;
  to_question: string | null;
  from_section: string | null;
  to_section: string | null;
  section_change: boolean;
  revisit: boolean;
}

export interface TimeQuestion {
  key: string;
  number: number;
  section_id: string;
  visits: number;
  viewing_seconds: number;
  first_visit_viewing_seconds: number;
  revisit_viewing_seconds: number;
  hidden_seconds: number;
  offline_seconds: number;
  overlay_seconds: number;
  result: string;
  time_class: string;
}

export interface HalfBlock {
  answered: number;
  correct: number;
  marks: Marks;
  max: Marks;
  viewing_seconds: number;
  accuracy: RatioV | null;
}

export interface TimeStrategy {
  attempt: AttemptBlock;
  telemetry: Telemetry;
  telemetry_note: string;
  heartbeat_count: number;
  totals: {
    elapsed_seconds: number;
    paused_seconds: number;
    foreground_seconds: number;
    viewing_seconds: number;
    hidden_seconds: number;
    offline_seconds: number;
    instructions_seconds: number;
    calculator_seconds: number;
    unattributed_seconds: number;
    uncertain_seconds: number;
    unfocused_viewing_seconds: number;
  };
  timeline: {
    visits: Visit[];
    transitions: Transition[];
    section_spans: { section_id: string; start_offset_seconds: number; end_offset_seconds: number; viewing_seconds: number }[];
    offline_intervals: { start: string; end: string; seconds: number }[];
  };
  questions: TimeQuestion[];
  speed_vs_correctness: { key: string; number: number; viewing_seconds: number; score: Marks; max_score: Marks; score_ratio: number | null; result: string }[];
  time_distribution: {
    bins: { label: string; from_seconds: number; count: number }[];
    questions_with_viewing_time: number;
    median_seconds: number | null;
    p90_seconds: number | null;
    p90_definition: string;
  };
  halves: { definition: string; midpoint: string; early: HalfBlock; late: HalfBlock };
  progression: {
    definition: string;
    points: { offset_seconds: number; at: string; question_key: string; number: number; credited: Marks; cumulative: Marks }[];
    uncredited_question_keys: string[];
  };
  anomalies: Record<string, number>;
  definitions: Record<string, string>;
}

export interface GroupRow {
  questions: number;
  attempted: number;
  correct: number;
  partial: number;
  incorrect: number;
  unanswered: number;
  marks: Marks;
  max_marks: Marks;
  marks_ratio: RatioV | null;
  strict_accuracy: RatioV | null;
  viewing_seconds: number;
  viewing_share: { value: number } | null;
}

export interface SectionRow extends GroupRow {
  id: string;
  title: string;
  subsections: (GroupRow & { id: string; title: string })[];
}

export interface TopicRow extends GroupRow {
  topic: string;
  denominator_questions: number;
  question_keys: string[];
  weak: boolean;
}

export interface SectionsTopics {
  attempt: AttemptBlock;
  sections: SectionRow[];
  by_question_type: (GroupRow & { type: string })[];
  by_difficulty: (GroupRow & { difficulty: string })[];
  topics: TopicRow[];
  topic_weaknesses: { topic: string; marks_ratio?: RatioV; question_keys?: string[] }[];
  topic_overlap: { note: string; tagged_questions: number; untagged_questions: number; sum_of_topic_question_counts: number };
  thresholds: { weak_topic_ratio: number; weak_topic_min_questions: number };
}

export interface CohortGroup {
  participants: number;
  available: boolean;
  reason?: string;
  mean_marks?: Marks;
  median_marks?: Marks;
  strict_accuracy?: RatioV | null;
  mean_viewing_seconds?: number | null;
  median_viewing_seconds?: number | null;
}

export interface CompareSection {
  id: string;
  title: string;
  your_marks: Marks;
  your_strict_accuracy: RatioV | null;
  your_viewing_seconds: number;
  cohort: CohortGroup;
  subsections?: CompareSection[];
}

export interface Compare {
  attempt: AttemptBlock;
  participants: number;
  this_attempt_is_ranked: boolean;
  completeness: { complete: boolean; reasons: { code: string; count?: number; message: string }[] };
  provisional?: boolean;
  rules: Record<string, string | number>;
  your_marks: Marks;
  available: boolean;
  reason?: string;
  rank?: { rank: number; of: number; tied_with: number; percentile: RatioV; beaten_percent: RatioV };
  withheld?: string[];
  marks?: {
    mean: Marks;
    median: Marks;
    difference_from_mean: Marks;
    top10: { available?: false; reason?: string; threshold?: Marks; mean_of_top_group?: Marks; group_size?: number; definition?: string };
  };
  sections?: CompareSection[];
  time_basis?: string;
}

export interface TimeReference {
  source: string;
  seconds: number;
}

export interface AnalyticsQuestion {
  key: string;
  number: number;
  section_id: string;
  subsection_id: string | null;
  type: string;
  difficulty: string;
  topics: string[];
  status: string;
  counted: boolean;
  score: Marks | null;
  max_score: Marks | null;
  result: Classification | null;
  negative: boolean;
  marked_for_review: boolean;
  bookmarked: boolean | null;
  visits: number;
  revisited: boolean;
  viewing_seconds: number;
  first_visit_viewing_seconds: number;
  revisit_viewing_seconds: number;
  time_intensive: boolean;
  time_reference: TimeReference | null;
  time_class: string;
}

export interface QuestionsAnalytics {
  attempt: AttemptBlock;
  total: number;
  count: number;
  bookmarks_available: boolean;
  classification_counts: Record<string, number>;
  classification_labels: Record<string, string>;
  reference_note: string;
  questions: AnalyticsQuestion[];
}

export interface ReviewFlags {
  marked_count: number;
  outcomes: Record<Classification, number>;
  marked_then_correct: RatioV | null;
  strict_accuracy_marked: RatioV | null;
  strict_accuracy_unmarked: RatioV | null;
  questions: { key: string; number: number; result: string; score: Marks; max_score: Marks; flag_changes: number; viewing_seconds: number }[];
  definition: string;
}

export interface ResponseChanges {
  questions_changed: number;
  unavailable_questions: number;
  note: string;
  questions: { key: string; number: number; change_count: number; state: 'available' | 'partial' | 'unavailable'; final_result: string; detail?: string; transition?: string }[];
  withheld?: string[];
  transitions?: Record<string, number>;
  net_marks_from_changes?: Marks;
  net_marks_definition?: string;
}

export interface Recommendation {
  rule: string;
  severity: 'high' | 'medium' | 'low' | 'info' | string;
  title: string;
  text: string;
  question_keys: string[];
  numbers: number[];
  evidence: Record<string, unknown>;
}

export interface Recommendations {
  method: string;
  recommendations: Recommendation[];
}

export interface HistoryAttempt {
  attempt_id: string;
  exam_id: string;
  exam_title: string;
  attempt_number: number;
  submitted_at: string | null;
  scores_released: boolean;
  score: { marks: Marks; max_attainable: Marks; percent_of_max: RatioV | null } | null;
}

export interface History {
  note: string;
  attempts: HistoryAttempt[];
  by_exam: { exam_id: string; exam_title: string; attempts: string[] }[];
  distinct_maxima: string[];
}

export type AppealCategory = 'wrong_key' | 'ambiguous' | 'content_error' | 'wrong_marking' | 'technical' | 'other';

export interface Appeal {
  id: string;
  attempt_id: string;
  question_key: string;
  category: AppealCategory;
  message: string;
  status: 'open' | 'under_review' | 'accepted' | 'rejected' | 'resolved';
  admin_response: string;
  regrade_run: number | null;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
}
