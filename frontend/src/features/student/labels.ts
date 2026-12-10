import { formatDateTime, formatDuration } from '@/lib/format';
import type { CatalogueExam, Classification, Schedule } from './api';
import type { TimingMode } from '@/lib/types';

/** Plain-language reason an attempt ended. */
export const SUBMIT_REASON_TEXT: Record<string, string> = {
  manual: 'Submitted by you',
  expired: 'Time expired (submitted automatically)',
  forced: 'Submitted by an administrator',
  integrity: 'Tab-switch limit exceeded (submitted automatically)',
  exam_closed: 'Examination closed (submitted automatically)',
};

export const submitReason = (code: string) => SUBMIT_REASON_TEXT[code] ?? (code || 'Submitted');

export const CLASSIFICATION_LABEL: Record<Classification, string> = {
  correct: 'Correct',
  partial: 'Partially correct',
  incorrect: 'Incorrect',
  unanswered: 'Unanswered',
};

/** Relative time for upcoming items: "3 h 20 min" (rounded up to the minute). */
export function relativeDuration(ms: number): string {
  const seconds = Math.max(60, Math.ceil(ms / 60_000) * 60);
  if (seconds >= 2 * 86400) {
    const days = Math.floor(seconds / 86400);
    const hours = Math.floor((seconds % 86400) / 3600);
    return hours ? `${days} d ${hours} h` : `${days} d`;
  }
  return formatDuration(seconds);
}

export interface ScheduleLine {
  label: string;
  value: string;
}

/**
 * The schedule facts that matter for a timing mode, in plain words.
 * Global: everyone starts together. Window: start any time inside it.
 */
export function scheduleLines(mode: TimingMode, s: Schedule): ScheduleLine[] {
  const lines: ScheduleLine[] = [];
  const at = (label: string, iso: string | null) => iso && lines.push({ label, value: formatDateTime(iso) });
  if (mode === 'global') {
    at('Starts for everyone', s.start_from);
    if (s.start_until && s.start_until !== s.start_from) at('Late entry until', s.start_until);
    at('Ends', s.ends_at);
  } else if (mode === 'window') {
    at('Opens', s.start_from);
    at('Start by', s.start_until);
    at('Window closes', s.ends_at);
  } else if (mode === 'individual') {
    at('Opens', s.start_from);
    at('Start by', s.start_until);
  } else {
    at('Opens', s.start_from);
    at('Closes', s.ends_at);
    if (!s.start_from && !s.ends_at) lines.push({ label: 'Availability', value: 'Open any time' });
  }
  return lines;
}

export function durationText(exam: Pick<CatalogueExam, 'duration_seconds' | 'timing_mode'>): string {
  return exam.timing_mode === 'untimed' || exam.duration_seconds == null ? 'Untimed' : formatDuration(exam.duration_seconds);
}

/** "Attempt 1 of 3", "Attempt 2 (unlimited retakes)" for the attempt about to start or last made. */
export function attemptLimitText(max: number | null | undefined): string {
  return max == null ? 'unlimited attempts' : max === 1 ? 'one attempt' : `${max} attempts`;
}

/** Used / limit / remaining in one plain phrase. */
export function attemptsUsedText(a: { used: number; max: number | null; remaining: number | null }): string {
  if (a.max == null) return `${a.used} used, no limit`;
  return `${a.used} of ${a.max} used, ${a.remaining ?? Math.max(0, a.max - a.used)} remaining`;
}

/** Why another attempt cannot start now, with the time when a cooldown ends. */
export function retakeBlockedText(
  reason: { code: string; message: string; details?: { available_at?: string; seconds_remaining?: number } } | null | undefined,
): string | null {
  if (!reason) return null;
  if (reason.code === 'cooldown_active' && reason.details?.seconds_remaining != null) {
    return `${reason.message} You can start again in ${relativeDuration(reason.details.seconds_remaining * 1000)}${reason.details.available_at ? ` (${formatDateTime(reason.details.available_at)})` : ''}.`;
  }
  return reason.message;
}
