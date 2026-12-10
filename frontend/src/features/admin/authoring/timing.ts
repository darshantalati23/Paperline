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
