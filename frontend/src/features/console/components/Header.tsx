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

  return (
    <header className="cbt-header">
      <div className="cbt-header-id">
        <h1 className="cbt-title" title={state.exam.title}>{state.exam.title}</h1>
        <span className="cbt-candidate">Candidate: {user?.display_name ?? user?.username ?? '—'}</span>
      </div>

      <div className="cbt-timers">
        {sectionTimed ? (
          <>
            <Countdown clock={c.clock} endsAt={sec!.window!.ends_at} label={`Section: ${sec!.title}`} />
            <Countdown clock={c.clock} endsAt={c.deadlineAt} label="Exam total" variant="secondary" />
          </>
        ) : (
          <Countdown clock={c.clock} endsAt={c.deadlineAt} label="Time left" />
        )}
      </div>

      <div className="cbt-header-actions">
        <SaveIndicator info={c.saveStatus} preview={c.api.preview} onRetry={() => c.queue.retryAll()} />
        <button type="button" className="cbt-hbtn" onClick={c.openInstructions} aria-label="Instructions">
          <span aria-hidden="true">Instructions</span>
        </button>
        {calc !== 'none' && (
          <button type="button" className="cbt-hbtn" onClick={c.toggleCalculator} aria-pressed={c.calculatorOpen} aria-label={`${calc === 'scientific' ? 'Scientific calculator' : 'Calculator'}`}>
            <span aria-hidden="true">Calculator</span>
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
