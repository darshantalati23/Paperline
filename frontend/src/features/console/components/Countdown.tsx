import { useEffect, useState } from 'react';
import { formatCountdown } from '@/lib/format';
import type { ServerClock } from '../logic/serverClock';

/** Re-renders a few times a second so the displayed seconds never stall. */
export function useTick(intervalMs = 250): number {
  const [n, setN] = useState(0);
  useEffect(() => {
    const id = window.setInterval(() => setN((v) => v + 1), intervalMs);
    return () => window.clearInterval(id);
  }, [intervalMs]);
  return n;
}

/** Time remaining until `endsAt` on the SERVER clock, in tabular numerals. */
export function Countdown({
  clock,
  endsAt,
  label,
  variant = 'primary',
  lowAtMs = 5 * 60_000,
}: {
  clock: ServerClock;
  endsAt: string | null;
  label: string;
  variant?: 'primary' | 'secondary';
  lowAtMs?: number;
}) {
  useTick();
  if (!endsAt) {
    return (
      <div className={`cbt-timer is-${variant}`}>
        <span className="cbt-timer-label">{label}</span>
        <span className="cbt-timer-value">No limit</span>
      </div>
    );
  }
  const left = Math.max(0, clock.msUntil(endsAt));
  const low = left <= lowAtMs;
  return (
    <div className={`cbt-timer is-${variant} ${low ? 'is-low' : ''}`} role="timer" aria-label={`${label}: ${formatCountdown(left)} remaining`}>
      <span className="cbt-timer-label">{label}</span>
      <span className="cbt-timer-value">{formatCountdown(left)}</span>
    </div>
  );
}

/** Large countdown used on the waiting screen. */
export function BigCountdown({ clock, endsAt }: { clock: ServerClock; endsAt: string }) {
  useTick();
  return <div className="cbt-big-count" role="timer">{formatCountdown(Math.max(0, clock.msUntil(endsAt)))}</div>;
}
