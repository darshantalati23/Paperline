import { formatTime } from '@/lib/format';
import type { PaperSection } from '@/lib/types';
import type { ConsoleController } from '../hooks/useConsole';
import { limitText } from '../logic/limits';
import { sectionState } from '../logic/navigation';

const STATE_TEXT: Record<string, string> = {
  locked: 'Locked',
  finished: 'Finished',
  upcoming: 'Upcoming',
  choice_pending: 'Choose first',
  not_selected: 'Not selected',
};

/** Section states the V2 server adds beyond the shared `SectionState` type. */
function rawState(s: PaperSection): string {
  return (s.state as string | undefined) ?? 'active';
}

function explain(s: PaperSection): string {
  switch (rawState(s)) {
    case 'locked': return `${s.title} is locked: its time window has ended or you have moved past it.`;
    case 'finished': return `${s.title} was finished. You cannot return to it.`;
    case 'upcoming': return `${s.title} is not open yet${s.window?.starts_at ? ` — it opens at ${formatTime(s.window.starts_at)}` : ''}.`;
    case 'choice_pending': return `${s.title} is one of the optional sections. Choose your sections first.`;
    case 'not_selected': return `${s.title} was not selected. It is not part of your paper.`;
    default: return s.title;
  }
}

/** Section tabs (+ subsection tabs for the section being viewed). */
export function SectionBar({ c }: { c: ConsoleController }) {
  const paper = c.paper!;
  const cur = c.currentSection;
  const currentSubId = c.currentQuestion?.subsection_id ?? null;
  // The limit of the part being viewed (its subsection first, else its section).
  const shown = cur
    ? c.limits.find((l) => l.nodeId === currentSubId) ?? c.limits.find((l) => l.nodeId === cur.id)
    : undefined;

  return (
    <nav className="cbt-sectionbar" aria-label="Sections">
      <div className="cbt-tabs" role="tablist" aria-label="Sections">
        {paper.sections.map((s) => {
          const raw = rawState(s);
          const st = sectionState(s);
          const selectable = st === 'active';
          const pendingChoice = raw === 'choice_pending';
          const selected = cur?.id === s.id;
          return (
            <button
              key={s.id}
              type="button"
              role="tab"
              className={`cbt-tab ${raw === 'not_selected' ? 'is-notselected' : ''}`}
              aria-selected={selected}
              aria-disabled={!selectable && !pendingChoice}
              title={explain(s)}
              onClick={() => {
                if (selectable) void c.selectSection(s.id);
                else if (pendingChoice) c.setChoiceOpen(true);
              }}
            >
              {s.title}
              {!selectable && <span className="cbt-tab-state">{STATE_TEXT[raw] ?? raw}</span>}
            </button>
          );
        })}
      </div>
      {cur && cur.subsections.length > 0 && (
        <div className="cbt-tabs" role="tablist" aria-label={`Parts of ${cur.title}`}>
          {cur.subsections.map((sub) => {
            const firstKey = sub.question_keys.find((k) => c.navCtx && c.accessible.has(k));
            return (
              <button
                key={sub.id}
                type="button"
                role="tab"
                className="cbt-tab is-sub"
                aria-selected={currentSubId === sub.id}
                aria-disabled={!firstKey}
                onClick={() => firstKey && void c.openQuestion(firstKey)}
              >
                {sub.title}
              </button>
            );
          })}
        </div>
      )}
      {shown && (
        <div className="cbt-limitchip" role="status" aria-live="polite" title={limitText(shown, shown.title)}>
          {limitText(shown, 'this ' + (shown.nodeId === currentSubId ? 'part' : 'section'))}
        </div>
      )}
    </nav>
  );
}
