/**
 * Student portal: response types and endpoint wrappers.
 *
 * Shapes follow docs/api/live-exams.md and the backend serialisers
 * (apps/attempts/catalogue.py, apps/results/analytics.py). Marks arrive as
 * `{exact, display}` pairs; the UI always formats `exact` with `formatScore`
 * so fractions such as "4/3" follow the shared display rule.
 */
import { api } from '@/lib/api';
import type { ChoiceOption, QuestionType, ResponsePayload, TimingMode } from '@/lib/types';
import type {
  Appeal,
  AppealCategory,
  Compare,
  Flags,
  History,
  Overview,
  QuestionsAnalytics,
  Recommendations,
  ResponseChanges,
  ReviewFlags,
  SectionsTopics,
  TimeStrategy,
} from './analyticsTypes';

export type Availability = 'in_progress' | 'completed' | 'available' | 'upcoming' | 'missed' | 'closed';

export interface Schedule {
  start_from: string | null;
  start_until: string | null;
  ends_at: string | null;
}

/** Retake information (catalogue rows and exam detail, docs/api/live-exams.md "Retakes"). */
export interface AttemptsInfo {
  used: number;
  max: number | null;
  remaining: number | null;
  cooldown_minutes: number;
  ranking: 'first' | 'latest' | 'highest';
  can_retake: boolean;
  retake_blocked_reason: { code: string; message: string; details?: { available_at?: string; seconds_remaining?: number } } | null;
  history: {
    id: string;
    number: number;
    status: 'in_progress' | 'submitted';
    started_at: string;
    submitted_at: string | null;
    submit_reason: string;
  }[];
}

export interface CatalogueExam {
  id: string;
  title: string;
  description: string;
  question_count: number;
  max_score: string;
  max_score_display: string;
  duration_seconds: number | null;
  timing_mode: TimingMode;
  sectional_timing: boolean;
  schedule: Schedule;
  availability: Availability;
  attempt: { id: string; status: 'in_progress' | 'submitted'; number?: number } | null;
  attempts?: AttemptsInfo;
  results: { scores_released: boolean; solutions_released: boolean };
}

export interface Catalogue {
  server_now: string;
  exams: CatalogueExam[];
}

export interface MarkingCount {
  summary: string;
  count: number;
}

export interface SectionInfo {
  id: string;
  title: string;
  instructions_md: string;
  question_count: number;
  max_score: string;
  max_score_display: string;
  marking: MarkingCount[];
}

export interface IntroSection extends SectionInfo {
  duration_seconds: number | null;
  subsections: SectionInfo[];
}

export interface ExamDetail {
  server_now: string;
  id: string;
  title: string;
  description: string;
  instructions_md: string;
  availability: Availability;
  totals: { question_count: number; max_score: string; max_score_display: string };
  marking: MarkingCount[];
  sections: IntroSection[];
  timing: {
    mode: TimingMode;
    duration_seconds: number | null;
    sectional: boolean;
    explanation: string;
  } & Schedule;
  navigation: { mode: string; lock_on_commit: boolean; explanation: string };
  integrity: { tab_switch_limit: number; on_exceed: 'log' | 'auto_submit'; explanation: string };
  warnings: { halfway: boolean; final_minutes: number };
  calculator: 'none' | 'basic' | 'scientific';
  attempt: { id: string; status: 'in_progress' | 'submitted'; number?: number } | null;
  attempts?: AttemptsInfo;
  can_start: boolean;
  start_blocked_reason: { code: string; message: string } | null;
  results: { scores_released: boolean; solutions_released: boolean };
}

export interface StartResponse {
  attempt_id: string;
  session_token: string | null;
  requires_takeover?: boolean;
  resumed?: boolean;
  attempt_number?: number;
}

export interface Receipt {
  attempt_id: string;
  exam_title: string;
  submitted_at: string | null;
  reason: string;
  receipt_code: string;
  answered: number;
  marked_for_review: number;
  total_questions: number;
  responses_digest: string;
  digest_algorithm: string;
}

export interface Score {
  exact: string;
  display: string;
}

export interface Ratio {
  ratio: string;
  percent: string;
}

export type ResultState = 'in_progress' | 'not_released' | 'pending_review' | 'available';

export interface ResultRow {
  attempt_id: string;
  exam_id: string;
  exam_title: string;
  attempt_number?: number;
  result_state?: ResultState;
  pending_review_message?: string | null;
  visible?: Flags;
  review_available?: boolean;
  status: 'in_progress' | 'submitted';
  started_at: string;
  submitted_at: string | null;
  submit_reason: string;
  receipt_code: string;
  scores_released: boolean;
  solutions_released: boolean;
  score: { total: Score; max: Score } | null;
}

export type Classification = 'correct' | 'partial' | 'incorrect' | 'unanswered';

export interface Counts {
  correct: number;
  partial: number;
  incorrect: number;
  unanswered: number;
}

export interface Breakdown {
  questions: number;
  marks: Score;
  max_marks: Score;
  counts: Counts;
  attempted: number;
  accuracy: Ratio | null;
  negative_marks_lost: Score;
  time_spent_seconds: number;
}

export interface SectionBreakdown extends Breakdown {
  id: string;
  title: string;
  subsections?: (Breakdown & { id: string; title: string })[];
}

export interface CohortStats {
  n: number;
  mean: Score | null;
  median: Score | null;
  highest: Score | null;
  lowest: Score | null;
  std_dev: string | null;
  percentile: string | null;
  percentile_definition: string;
  small_cohort: boolean;
  incomplete: boolean;
}

export interface AttemptResult {
  attempt: {
    id: string;
    exam_id: string;
    exam_title: string;
    started_at: string;
    submitted_at: string | null;
    submit_reason: string;
    duration_seconds: number | null;
    number?: number;
  };
  score: { total: Score; max: Score };
  visible?: Flags;
  grade_revision?: { number: number; kind: string; at: string } | null;
  counts: Counts & { attempted: number; total: number };
  accuracy: { definition: string; value: Ratio | null };
  negative_marks_lost: Score;
  time_spent_seconds: number;
  sections: SectionBreakdown[];
  time_allocation: { section_id: string; title: string; seconds: number; share: Ratio | null }[];
  topics: (Breakdown & { topic: string })[];
  rank?: {
    rank: number | null;
    of: number;
    counts_for_ranking?: boolean;
    ranking_policy?: 'first' | 'latest' | 'highest';
    percentile?: string | null;
    percentile_definition?: string;
  };
  cohort?: CohortStats;
  result_state?: 'available';
}

/** What `GET attempts/{id}/result` returns while grading is incomplete: never a score. */
export interface PendingReviewResult {
  attempt: { id: string; exam_id: string; exam_title: string };
  result_state: 'pending_review';
  message: string;
  score: null;
}

export interface ReviewQuestion {
  key: string;
  number: number;
  type: QuestionType;
  title: string;
  section_id: string;
  subsection_id: string | null;
  group_id: string | null;
  content_md: string;
  definition: {
    options?: ChoiceOption[];
    left?: ChoiceOption[];
    right?: ChoiceOption[];
    items?: ChoiceOption[];
    fields?: { id: string; label: string; unit?: string }[];
    unit?: string;
  };
  marking_summary: string;
  topics: string[];
  difficulty: string;
  status?: 'graded' | 'error' | 'dropped';
  counted?: boolean;
  note?: string;
  /** Present once `responses` is released. */
  response?: { payload: ResponsePayload; marked_for_review: boolean };
  score?: Score | null;
  max_score?: Score | null;
  classification?: Classification | null;
  time_spent_seconds?: number;
  /** Present once `answers` is released. */
  explanation?: string;
  answer_key?: Record<string, unknown>;
  correct_option_labels?: string[];
  /** Present once `solutions` is released. */
  solution_md?: string;
}

export interface Review {
  attempt: { id: string; exam_title: string };
  visible?: Flags;
  sections: {
    id: string;
    title: string;
    question_keys: string[];
    subsections: { id: string; title: string; question_keys: string[] }[];
  }[];
  groups: Record<string, { id: string; title: string; content_md: string }>;
  questions: ReviewQuestion[];
}

export const studentApi = {
  catalogue: (signal?: AbortSignal) => api.get<Catalogue>('/api/student/exams', signal),
  exam: (id: string, signal?: AbortSignal) => api.get<ExamDetail>(`/api/student/exams/${id}`, signal),
  start: (id: string, takeover = false) =>
    api.post<StartResponse>(`/api/student/exams/${id}/start`, takeover ? { acknowledged: true, takeover: true } : { acknowledged: true }),
  receipt: (attemptId: string, signal?: AbortSignal) => api.get<Receipt>(`/api/student/attempts/${attemptId}/receipt`, signal),
  results: (signal?: AbortSignal) => api.get<{ results: ResultRow[] }>('/api/student/results', signal),
  result: (attemptId: string, signal?: AbortSignal) =>
    api.get<AttemptResult | PendingReviewResult>(`/api/student/attempts/${attemptId}/result`, signal),
  review: (attemptId: string, signal?: AbortSignal) => api.get<Review>(`/api/student/attempts/${attemptId}/review`, signal),
  appeals: (attemptId: string, signal?: AbortSignal) =>
    api.get<{ appeals: Appeal[] }>(`/api/student/attempts/${attemptId}/appeals`, signal),
  createAppeal: (attemptId: string, body: { question_key: string; category: AppealCategory; message: string }) =>
    api.post<Appeal>(`/api/student/attempts/${attemptId}/appeals`, body),
  bookmark: (attemptId: string, questionKey: string) =>
    api.post<unknown>('/api/student/learning/bookmarks', { attempt_id: attemptId, question_key: questionKey }),
};

const analyticsPath = (attemptId: string, name: string, query = '') =>
  `/api/student/analytics/attempts/${attemptId}/${name}${query}`;

export const analyticsApi = {
  overview: (id: string, signal?: AbortSignal) => api.get<Overview>(analyticsPath(id, 'overview'), signal),
  timeStrategy: (id: string, signal?: AbortSignal) => api.get<TimeStrategy>(analyticsPath(id, 'time-strategy'), signal),
  sectionsTopics: (id: string, signal?: AbortSignal) => api.get<SectionsTopics>(analyticsPath(id, 'sections-topics'), signal),
  compare: (id: string, signal?: AbortSignal) => api.get<Compare>(analyticsPath(id, 'compare'), signal),
  questions: (id: string, signal?: AbortSignal) => api.get<QuestionsAnalytics>(analyticsPath(id, 'questions'), signal),
  reviewFlags: (id: string, signal?: AbortSignal) => api.get<ReviewFlags>(analyticsPath(id, 'review-flags'), signal),
  responseChanges: (id: string, signal?: AbortSignal) => api.get<ResponseChanges>(analyticsPath(id, 'response-changes'), signal),
  recommendations: (id: string, signal?: AbortSignal) => api.get<Recommendations>(analyticsPath(id, 'recommendations'), signal),
  history: (signal?: AbortSignal) => api.get<History>('/api/student/analytics/history', signal),
};


/** The console reads this key to authenticate attempt writes. */
export const sessionStorageKey = (attemptId: string) => `paperline.session.${attemptId}`;
