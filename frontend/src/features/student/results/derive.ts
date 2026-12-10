/**
 * Pure formatting and derivation helpers for the result experience.
 * Nothing here talks to the network, so it is unit-tested directly.
 */
import { formatScore } from '@/lib/format';
import type { AnalyticsQuestion, Flags, HistoryAttempt, Marks, RatioV, Telemetry, TimeStrategy } from '../analyticsTypes';
import type { ResultRow } from '../api';

export const TABS = [
  { id: 'overview', label: 'Overview' },
  { id: 'time', label: 'Time and strategy' },
  { id: 'sections', label: 'Sections and topics' },
  { id: 'compare', label: 'Compare' },
  { id: 'solutions', label: 'Solutions' },
] as const;

export type TabId = (typeof TABS)[number]['id'];

export const isTab = (value: string | undefined): value is TabId => TABS.some((t) => t.id === value);

/** What each tab needs from the release flags (see docs/v2/analytics.md section 3). */
export function tabAvailability(flags: Flags | undefined): Record<TabId, { available: boolean; reason?: string }> {
  if (!flags) {
    return Object.fromEntries(TABS.map((t) => [t.id, { available: true }])) as Record<TabId, { available: boolean }>;
  }
  const breakdown = { available: flags.breakdown, reason: 'The detailed breakdown has not been released yet.' };
  return {
    overview: { available: flags.scores, reason: 'Scores have not been released yet.' },
    time: breakdown,
    sections: breakdown,
    compare: {
      available: flags.scores && (flags.cohort || flags.ranks),
      reason: 'Neither the cohort statistics nor the ranking have been released.',
    },
    solutions: {
      available: flags.responses || flags.answers || flags.solutions,
      reason: 'Questions, answers and solutions have not been released yet.',
    },
  };
}

export const marks = (m: Marks | null | undefined): string => (m ? formatScore(m.exact) : '—');

/** "85.71" -> "85.71%"; the API already rounds to 2 dp, we drop trailing zeros. */
export function percent(r: RatioV | { percent: string } | null | undefined): string {
  if (!r) return '—';
  return `${formatScore(r.percent)}%`;
}

/** Exact seconds for short spans: 45 -> "45 s", 110 -> "1 min 50 s", 3725 -> "1 h 2 min". */
export function seconds(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—';
  const s = Math.max(0, Math.round(value));
  if (s < 60) return `${s} s`;
  if (s < 3600) {
    const m = Math.floor(s / 60);
    const rest = s % 60;
    return rest ? `${m} min ${rest} s` : `${m} min`;
  }
  const h = Math.floor(s / 3600);
  const m = Math.round((s % 3600) / 60);
  return m ? `${h} h ${m} min` : `${h} h`;
}

/** Plain-language state of the time measurements. */
export const TELEMETRY_LABEL: Record<Telemetry, string> = {
  full: 'Full coverage',
  partial: 'Partial coverage',
  legacy: 'Legacy (no connection data)',
};

export const TELEMETRY_EXPLANATION: Record<Telemetry, string> = {
  full: 'Connection signals cover almost the whole attempt, so offline periods could be detected.',
  partial: 'Connection signals cover only part of the attempt; offline periods may be missing or approximate.',
  legacy: 'No connection signals were recorded for this attempt, so offline time cannot be observed and all viewing time is marked uncertain.',
};

/** Classification wording for question rows (mirrors the API's `classification_labels`). */
export const TIME_CLASS_FALLBACK: Record<string, string> = {
  efficient_correct: 'Correct within the expected time',
  slow_correct: 'Correct, but took much longer than expected',
  fast_incorrect: 'Incorrect after a very short time',
  slow_incorrect: 'Incorrect after a long time',
  incorrect_typical: 'Incorrect (time close to expected)',
  partial: 'Partially correct',
  unanswered_high_time: 'Unanswered despite a long time on the question',
  unanswered: 'Unanswered',
  unclassified_no_reference: 'No reference time available',
};

export const REFERENCE_SOURCE_LABEL: Record<string, string> = {
  setter_estimate: 'setter estimate',
  cohort_median: 'median of fully correct participants',
};

export const referenceLabel = (source: string) => REFERENCE_SOURCE_LABEL[source] ?? source.replace(/_/g, ' ');

// --- Solutions filters --------------------------------------------------------------------------

export type SolutionFilter =
  | 'all'
  | 'incorrect'
  | 'partial'
  | 'unanswered'
  | 'negative'
  | 'marked'
  | 'bookmarked'
  | 'revisited'
  | 'time_intensive';

export const SOLUTION_FILTERS: { id: SolutionFilter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'incorrect', label: 'Incorrect' },
  { id: 'partial', label: 'Partial' },
  { id: 'unanswered', label: 'Unanswered' },
  { id: 'negative', label: 'Negative marks' },
  { id: 'marked', label: 'Marked for review' },
  { id: 'bookmarked', label: 'Saved' },
  { id: 'revisited', label: 'Revisited' },
  { id: 'time_intensive', label: 'Time-intensive' },
];

/** The fields a filter looks at: from the analytics row when we have it, else from the review row. */
export interface FilterSubject {
  classification: string | null | undefined;
  negative?: boolean;
  marked?: boolean;
  bookmarked?: boolean;
  revisited?: boolean;
  timeIntensive?: boolean;
}

export function matchesFilter(s: FilterSubject, filter: SolutionFilter): boolean {
  switch (filter) {
    case 'all':
      return true;
    case 'incorrect':
    case 'partial':
    case 'unanswered':
      return s.classification === filter;
    case 'negative':
      return !!s.negative;
    case 'marked':
      return !!s.marked;
    case 'bookmarked':
      return !!s.bookmarked;
    case 'revisited':
      return !!s.revisited;
    case 'time_intensive':
      return !!s.timeIntensive;
  }
}

/** Filters that cannot be evaluated with the data at hand are hidden rather than showing a false zero. */
export function filterAvailable(filter: SolutionFilter, haveAnalytics: boolean, haveResponses: boolean): boolean {
  if (filter === 'all') return true;
  if (['incorrect', 'partial', 'unanswered', 'marked'].includes(filter)) return haveResponses || haveAnalytics;
  return haveAnalytics;
}

export function toSubject(
  review: { classification?: string | null; response?: { marked_for_review: boolean } },
  analytics: AnalyticsQuestion | undefined,
  bookmarked: boolean,
): FilterSubject {
  return {
    classification: analytics?.result ?? review.classification,
    negative: analytics?.negative,
    marked: analytics ? analytics.marked_for_review : review.response?.marked_for_review,
    bookmarked: bookmarked || !!analytics?.bookmarked,
    revisited: analytics?.revisited,
    timeIntensive: analytics?.time_intensive,
  };
}

// --- Time and strategy -------------------------------------------------------------------------

export interface TimelineBlock {
  key: string;
  number: number;
  visit: number;
  leftPct: number;
  widthPct: number;
  startSeconds: number;
  endSeconds: number;
  sectionIndex: number;
}

/** Positions of each question visit along the attempt's elapsed time, as percentages of `elapsed`. */
export function timelineBlocks(ts: TimeStrategy, numberByKey: Map<string, number>, sectionOrder: string[]): TimelineBlock[] {
  const total = Math.max(1, ts.totals.elapsed_seconds + ts.totals.paused_seconds);
  return ts.timeline.visits.map((v) => {
    const length = Math.max(0, v.foreground_seconds + v.hidden_seconds + v.offline_seconds + v.overlay_seconds);
    const span = Math.max(length, v.viewing_seconds);
    const start = v.offset_seconds;
    return {
      key: v.question_key,
      number: numberByKey.get(v.question_key) ?? 0,
      visit: v.visit,
      leftPct: Math.min(100, (start / total) * 100),
      widthPct: Math.max(0.4, Math.min(100 - (start / total) * 100, (span / total) * 100)),
      startSeconds: start,
      endSeconds: start + span,
      sectionIndex: Math.max(0, sectionOrder.indexOf(v.section_id)),
    };
  });
}

/** Compared with the reference, in plain words. Never judges effort. */
export function versusReference(viewing: number, reference: number | null | undefined): string {
  if (!reference || reference <= 0) return 'no reference';
  const ratio = viewing / reference;
  if (ratio >= 1.5) return `${ratio.toFixed(1)}x reference`;
  if (ratio <= 0.5) return `${ratio.toFixed(1)}x reference`;
  return 'close to reference';
}

// --- Retake ranking on the results list --------------------------------------------------------

/**
 * Which attempt of each exam counts for ranking, according to the exam's ranking policy.
 * `highest` needs every submitted score: when one is not released we cannot tell, so we say nothing.
 * Returns a set of attempt ids that are known to count, and a set of exams where it is undetermined.
 */
export function countingAttempts(
  rows: Pick<ResultRow, 'attempt_id' | 'exam_id' | 'status' | 'attempt_number' | 'score' | 'result_state'>[],
  policyByExam: Map<string, 'first' | 'latest' | 'highest'>,
): { counting: Set<string>; undetermined: Set<string> } {
  const byExam = new Map<string, typeof rows>();
  for (const r of rows) {
    if (r.status !== 'submitted') continue;
    byExam.set(r.exam_id, [...(byExam.get(r.exam_id) ?? []), r]);
  }
  const counting = new Set<string>();
  const undetermined = new Set<string>();
  for (const [examId, list] of byExam) {
    const policy = policyByExam.get(examId);
    const ordered = [...list].sort((a, b) => (a.attempt_number ?? 0) - (b.attempt_number ?? 0));
    if (!policy) {
      undetermined.add(examId);
    } else if (policy === 'first') {
      counting.add(ordered[0].attempt_id);
    } else if (policy === 'latest') {
      counting.add(ordered[ordered.length - 1].attempt_id);
    } else if (ordered.length === 1) {
      counting.add(ordered[0].attempt_id);
    } else if (ordered.some((r) => !r.score)) {
      undetermined.add(examId);
    } else {
      const toNumber = (v: string) => (v.includes('/') ? Number(v.split('/')[0]) / Number(v.split('/')[1]) : Number(v));
      let best = ordered[0];
      for (const r of ordered) if (toNumber(r.score!.total.exact) > toNumber(best.score!.total.exact)) best = r;
      counting.add(best.attempt_id);
    }
  }
  return { counting, undetermined };
}

export const RANKING_TEXT: Record<'first' | 'latest' | 'highest', string> = {
  first: 'Your first attempt counts for ranking.',
  latest: 'Your most recent attempt counts for ranking.',
  highest: 'Your highest-scoring attempt counts for ranking.',
};

// --- History -----------------------------------------------------------------------------------

export const APPEAL_CATEGORIES: { id: string; label: string }[] = [
  { id: 'wrong_key', label: 'The answer key looks wrong' },
  { id: 'ambiguous', label: 'The question is ambiguous' },
  { id: 'content_error', label: 'There is an error in the question or solution' },
  { id: 'wrong_marking', label: 'The marking looks wrong' },
  { id: 'technical', label: 'A technical problem affected my answer' },
  { id: 'other', label: 'Something else' },
];

export const APPEAL_STATUS_LABEL: Record<string, string> = {
  open: 'Open',
  under_review: 'Under review',
  accepted: 'Accepted',
  rejected: 'Not accepted',
  resolved: 'Resolved',
};

/** Attempts of one exam together, most recently submitted exam first. Exams are never merged. */
export function groupHistory(attempts: HistoryAttempt[], byExam: { exam_id: string; exam_title: string; attempts: string[] }[]) {
  const byId = new Map(attempts.map((a) => [a.attempt_id, a]));
  return byExam
    .map((g) => {
      const rows = g.attempts
        .map((id) => byId.get(id))
        .filter((a): a is HistoryAttempt => !!a)
        .sort((a, b) => a.attempt_number - b.attempt_number);
      const latest = rows.reduce((t, r) => Math.max(t, r.submitted_at ? new Date(r.submitted_at).getTime() : 0), 0);
      return { examId: g.exam_id, title: g.exam_title, rows, latest };
    })
    .filter((g) => g.rows.length > 0)
    .sort((a, b) => b.latest - a.latest);
}
