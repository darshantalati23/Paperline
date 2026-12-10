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

export type Availability = 'in_progress' | 'completed' | 'available' | 'upcoming' | 'missed' | 'closed';

export interface Schedule {
  start_from: string | null;
  start_until: string | null;
  ends_at: string | null;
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
  attempt: { id: string; status: 'in_progress' | 'submitted' } | null;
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
  attempt: { id: string; status: 'in_progress' | 'submitted' } | null;
  can_start: boolean;
  start_blocked_reason: { code: string; message: string } | null;
  results: { scores_released: boolean; solutions_released: boolean };
}

export interface StartResponse {
  attempt_id: string;
  session_token: string | null;
  requires_takeover?: boolean;
  resumed?: boolean;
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

export interface ResultRow {
  attempt_id: string;
  exam_id: string;
  exam_title: string;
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
  };
  score: { total: Score; max: Score };
  counts: Counts & { attempted: number; total: number };
  accuracy: { definition: string; value: Ratio | null };
  negative_marks_lost: Score;
  time_spent_seconds: number;
  sections: SectionBreakdown[];
  time_allocation: { section_id: string; title: string; seconds: number; share: Ratio | null }[];
  topics: (Breakdown & { topic: string })[];
  rank: { rank: number | null; of: number };
  cohort: CohortStats;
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
  response: { payload: ResponsePayload; marked_for_review: boolean };
  score: Score;
  max_score: Score;
  classification: Classification;
  explanation: string;
  time_spent_seconds: number;
  answer_key: Record<string, unknown>;
  solution_md: string;
  correct_option_labels?: string[];
}

export interface Review {
  attempt: { id: string; exam_title: string };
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
  result: (attemptId: string, signal?: AbortSignal) => api.get<AttemptResult>(`/api/student/attempts/${attemptId}/result`, signal),
  review: (attemptId: string, signal?: AbortSignal) => api.get<Review>(`/api/student/attempts/${attemptId}/review`, signal),
};

/** The console reads this key to authenticate attempt writes. */
export const sessionStorageKey = (attemptId: string) => `paperline.session.${attemptId}`;
