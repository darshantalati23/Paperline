import { formatCountdown } from '@/lib/format';
import type { ConsoleController } from '../hooks/useConsole';
import { useTick } from './Countdown';

/** Per-question countdown shown in the question header (only for questions that have a timer). */
export function QuestionTimer({ c, qkey }: { c: ConsoleController; qkey: string }) {
  useTick(500);
  const left = c.questionTimerLeftMs(qkey);
  if (left === null) return null;
  if (left <= 0) {
    return (
      <span className="cbt-qtimer is-over" role="timer" aria-label="Question time is over">
        Question time over
      </span>
    );
  }
  const low = left <= 10_000;
  return (
    <span className={`cbt-qtimer ${low ? 'is-low' : ''} ${c.paused ? 'is-paused' : ''}`} role="timer" aria-label={`Time left for this question: ${formatCountdown(left)}${c.paused ? ', paused' : ''}`}>
      Question time: <strong>{formatCountdown(left)}</strong>
    </span>
  );
}
