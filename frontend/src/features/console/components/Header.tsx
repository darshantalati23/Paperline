import { useAuth } from '@/features/auth/AuthContext';
import type { ConsoleController } from '../hooks/useConsole';
import { Countdown } from './Countdown';
import { SaveIndicator } from './SaveIndicator';

export function Header({ c }: { c: ConsoleController }) {
  const { user } = useAuth();
  const state = c.state!;
  const calc = state.exam.policies.calculator;
  const sec = c.activeSection;
  const sectionTimed = c.sectional && sec?.window?.ends_at;
  const frozen = c.pausedAt;
  const messages = c.announcements.length;
  const unseen = c.unseenAnnouncements.length;

  return (
    <header className="cbt-header">
      <div className="cbt-header-id">
        <h1 className="cbt-title" title={state.exam.title}>{state.exam.title}</h1>
        <span className="cbt-candidate">
          Candidate: {user?.display_name ?? user?.username ?? '—'}
          {c.attemptNumber > 1 && <strong className="cbt-attempt-no"> · Attempt {c.attemptNumber}</strong>}
          {c.extraSeconds > 0 && <span className="cbt-extra-time"> · +{Math.round(c.extraSeconds / 60)} min extra time</span>}
        </span>
      </div>

      <div className="cbt-timers">
        {sectionTimed ? (
          <>
            <Countdown clock={c.clock} endsAt={sec!.window!.ends_at} label={`Section: ${sec!.title}`} frozenAt={frozen} />
            <Countdown clock={c.clock} endsAt={c.deadlineAt} label="Exam total" variant="secondary" frozenAt={frozen} />
          </>
        ) : (
          <Countdown clock={c.clock} endsAt={c.deadlineAt} label="Time left" frozenAt={frozen} />
        )}
      </div>

      <div className="cbt-header-actions">
        <SaveIndicator info={c.saveStatus} preview={c.api.preview} onRetry={() => c.queue.retryAll()} />
        {messages > 0 && (
          <button type="button" className="cbt-hbtn" onClick={c.openAnnouncements} aria-label={`Messages from the invigilator, ${unseen} new`}>
            <span aria-hidden="true"><span className="cbt-long">Messages</span><span className="cbt-short">Msgs</span>{unseen > 0 ? ` (${unseen})` : ''}</span>
          </button>
        )}
        <button type="button" className="cbt-hbtn" onClick={c.openInstructions} aria-label="Instructions">
          <span aria-hidden="true"><span className="cbt-long">Instructions</span><span className="cbt-short">Info</span></span>
        </button>
        {calc !== 'none' && (
          <button type="button" className="cbt-hbtn" onClick={c.toggleCalculator} aria-pressed={c.calculatorOpen} aria-label={`${calc === 'scientific' ? 'Scientific calculator' : 'Calculator'}`}>
            <span aria-hidden="true"><span className="cbt-long">Calculator</span><span className="cbt-short">Calc</span></span>
          </button>
        )}
        <button
          type="button"
          className="cbt-hbtn cbt-palette-toggle"
          onClick={() => c.setPaletteOpen(!c.paletteOpen)}
          aria-expanded={c.paletteOpen}
          aria-controls="cbt-panel"
          aria-label="Question palette"
        >
          <span aria-hidden="true">Palette</span>
        </button>
      </div>
    </header>
  );
}
