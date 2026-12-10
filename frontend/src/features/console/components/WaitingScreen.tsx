import { formatTime } from '@/lib/format';
import type { ConsoleController } from '../hooks/useConsole';
import { BigCountdown } from './Countdown';

/** Shown between section windows, or when every section is finished. */
export function WaitingScreen({ c }: { c: ConsoleController }) {
  const w = c.waiting!;
  return (
    <div className="cbt-center">
      <div className="cbt-card" role="status" aria-live="polite">
        {w.upcoming && w.startsAt ? (
          <>
            <h1>Section finished</h1>
            <p>Your answers so far are saved. <strong>{w.upcoming.title}</strong> opens at {formatTime(w.startsAt)}.</p>
            <BigCountdown clock={c.clock} endsAt={w.startsAt} />
            <p className="cbt-hint">The next section opens automatically; you do not need to do anything. You cannot go back to finished sections.</p>
          </>
        ) : (
          <>
            <h1>All sections finished</h1>
            <p>You have completed every section. Submit your test when you are ready.</p>
            <button type="button" className="cbt-dlg-btn is-danger" onClick={c.openSubmit}>Submit Test</button>
          </>
        )}
      </div>
    </div>
  );
}
