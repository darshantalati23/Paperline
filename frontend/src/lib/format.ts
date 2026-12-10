/**
 * Formatting helpers. Authoritative times arrive from the API as UTC ISO
 * strings and are always displayed in the user's own timezone.
 */

const dateTimeFmt = new Intl.DateTimeFormat(undefined, {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
});
const timeFmt = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const dateFmt = new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short', year: 'numeric' });

export const userTimeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;

export function formatDateTime(iso: string | null | undefined): string {
  return iso ? dateTimeFmt.format(new Date(iso)) : '—';
}

export function formatDate(iso: string | null | undefined): string {
  return iso ? dateFmt.format(new Date(iso)) : '—';
}

export function formatTime(iso: string | null | undefined): string {
  return iso ? timeFmt.format(new Date(iso)) : '—';
}

/** 5400 → "1 h 30 min"; 45 → "45 s". */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null) return '—';
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (h && m) return `${h} h ${m} min`;
  if (h) return `${h} h`;
  if (m) return `${m} min`;
  return `${s} s`;
}

/** Countdown display "HH:MM:SS" (or "MM:SS" under an hour). */
export function formatCountdown(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n: number) => String(n).padStart(2, '0');
  return h > 0 ? `${pad(h)}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

/**
 * Display a mark string from the API ("4", "-1/3", "2.5") rounded to 2 dp,
 * matching the backend display policy (half-up, trailing zeros removed).
 */
export function formatScore(value: string | number | null | undefined): string {
  if (value == null || value === '') return '—';
  let n: number;
  if (typeof value === 'number') n = value;
  else if (value.includes('/')) {
    const [a, b] = value.split('/').map(Number);
    n = a / b;
  } else n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  const rounded = Math.sign(n) * Math.round(Math.abs(n) * 100 + Number.EPSILON) / 100;
  const text = rounded.toFixed(2).replace(/\.?0+$/, '');
  return text === '-0' ? '0' : text.replace('-', '−');
}

export function pluralize(n: number, singular: string, plural = `${singular}s`): string {
  return `${n} ${n === 1 ? singular : plural}`;
}
