/** Date/time and schedule helpers shared by the exam list and settings page. */
import { formatDateTime, formatDuration, userTimeZone } from '@/lib/format';
import type { Exam, TimingMode } from './types';

export const TIMING_LABELS: Record<TimingMode, string> = {
  untimed: 'Untimed',
  global: 'Synchronised start',
  window: 'Window',
  individual: 'Individual countdown',
};

export { userTimeZone };

/** ISO (UTC) -> value for <input type="datetime-local"> in the admin's own timezone. */
export function toLocalInput(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** datetime-local value -> ISO UTC string (null when empty or invalid). */
export function fromLocalInput(value: string): string | null {
  if (!value) return null;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

type Timing = Pick<
  Exam,
  'timing_mode' | 'duration_seconds' | 'opens_at' | 'closes_at' | 'late_entry_seconds' | 'latest_start_at' | 'allow_shortened_attempts' | 'sectional_timing'
>;

/** Short form for tables: "Synchronised · 3 h · 12 Dec 2026, 09:00". */
export function scheduleBrief(e: Timing): string {
  const dur = e.sectional_timing ? 'sectional' : e.duration_seconds ? formatDuration(e.duration_seconds) : null;
  const when = e.timing_mode === 'individual' ? e.latest_start_at : e.opens_at;
  return [TIMING_LABELS[e.timing_mode], dur, when ? formatDateTime(when) : null].filter(Boolean).join(' · ');
}

export interface ScheduleExtras {
  hardClose?: boolean;
  /** `null` = unlimited, absent = not described. */
  maxAttempts?: number | null;
  cooldownMinutes?: number;
  carryForward?: boolean;
  earlyFinish?: boolean;
  questionTimerSeconds?: number | null;
  choose?: number | null;
}

const secondsText = (s: number) => (s < 60 ? `${s} seconds` : s % 60 === 0 ? `${s / 60} min` : `${Math.floor(s / 60)} min ${s % 60} s`);

/** Sentences about retakes, hard close and timers, appended to the schedule description. */
export function describeExtras(e: Timing, x: ScheduleExtras): string {
  const out: string[] = [];
  const at = (iso: string | null) => (iso ? formatDateTime(iso) : '(not set)');
  if (x.maxAttempts !== undefined) {
    out.push(
      x.maxAttempts === null ? 'Students may retake it as often as they like'
      : x.maxAttempts === 1 ? 'Each student has a single attempt'
      : `Each student may attempt it up to ${x.maxAttempts} times`,
    );
    if (x.maxAttempts !== 1 && x.cooldownMinutes) out[out.length - 1] += `, waiting at least ${formatDuration(x.cooldownMinutes * 60)} after each submission`;
    out[out.length - 1] += '.';
  }
  if (x.hardClose) {
    out.push(`Hard close: no attempt, including ones with extra time, runs past ${at(e.closes_at)}.`);
  } else if (e.closes_at && e.timing_mode !== 'untimed') {
    out.push('Without a hard close, accommodations may let an individual attempt run past the closing time.');
  }
  if (x.carryForward && e.sectional_timing) out.push('Finishing a section early adds its unused time to the next section.');
  else if (e.sectional_timing && x.earlyFinish === false) out.push('Sections cannot be finished early; students wait for the next one to open.');
  if (x.questionTimerSeconds) out.push(`Each question is limited to ${secondsText(x.questionTimerSeconds)} unless a section says otherwise.`);
  if (x.choose) out.push(`Students choose ${x.choose} of the offered sections.`);
  return out.join(' ');
}

/** Plain-language description of the resulting schedule, shown beside the timing controls. */
export function describeSchedule(e: Timing, sectionMinutes?: number): string {
  const total = e.sectional_timing ? (sectionMinutes ? sectionMinutes * 60 : null) : e.duration_seconds;
  const dur = total ? formatDuration(total) : 'an unset duration';
  const at = (iso: string | null) => (iso ? formatDateTime(iso) : '(not set)');
  const sect = e.sectional_timing ? ' Each section has its own fixed window; time in one section does not carry over.' : '';
  switch (e.timing_mode) {
    case 'untimed':
      return `No time limit. ${e.opens_at ? `Students can start from ${at(e.opens_at)}` : 'Students can start at any time'}${e.closes_at ? ` until ${at(e.closes_at)}` : ''}.`;
    case 'global': {
      const late = e.late_entry_seconds ?? 0;
      return `Everyone starts together at ${at(e.opens_at)} and the examination runs for ${dur}, ending for all at the same moment. ${
        late ? `Students may still join until ${e.opens_at ? formatDateTime(new Date(new Date(e.opens_at).getTime() + late * 1000).toISOString()) : '…'}, but they do not get extra time.` : 'Nobody can join after the start.'
      }${sect}`;
    }
    case 'window':
      return `Students may start between ${at(e.opens_at)} and ${at(e.closes_at)}. Each gets ${dur} from their own start${
        e.allow_shortened_attempts ? ', or less if the window closes first' : ', and can only start if a full attempt fits before the window closes'
      }.${sect}`;
    case 'individual':
      return `${e.opens_at ? `From ${at(e.opens_at)}, each` : 'Each'} student may start at any time up to ${at(e.latest_start_at)}, then gets ${dur} from their own start.${sect}`;
  }
}

export { formatDateTime, formatDuration };
