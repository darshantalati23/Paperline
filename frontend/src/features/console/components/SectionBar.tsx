import { formatTime } from '@/lib/format';
import type { PaperSection } from '@/lib/types';
import type { ConsoleController } from '../hooks/useConsole';
import { sectionState } from '../logic/navigation';

const STATE_TEXT: Record<string, string> = {
  locked: 'Locked',
  finished: 'Finished',
  upcoming: 'Upcoming',
};

function explain(s: PaperSection): string {
  switch (sectionState(s)) {
    case 'locked': return `${s.title} is locked: its time window has ended or you have moved past it.`;
    case 'finished': return `${s.title} was finished. You cannot return to it.`;
    case 'upcoming': return `${s.title} is not open yet${s.window?.starts_at ? ` — it opens at ${formatTime(s.window.starts_at)}` : ''}.`;
    default: return s.title;
  }
}

/** Section tabs (+ subsection tabs for the section being viewed). */
export function SectionBar({ c }: { c: ConsoleController }) {
  const paper = c.paper!;
  const cur = c.currentSection;
  const currentSubId = c.currentQuestion?.subsection_id ?? null;

  return (
    <nav className="cbt-sectionbar" aria-label="Sections">
      <div className="cbt-tabs" role="tablist" aria-label="Sections">
        {paper.sections.map((s) => {
          const st = sectionState(s);
          const selectable = st === 'active';
          const selected = cur?.id === s.id;
          return (
            <button
              key={s.id}
              type="button"
              role="tab"
              className="cbt-tab"
              aria-selected={selected}
              aria-disabled={!selectable}
              title={explain(s)}
              onClick={() => selectable && void c.selectSection(s.id)}
            >
              {s.title}
              {!selectable && <span className="cbt-tab-state">{STATE_TEXT[st] ?? st}</span>}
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
    </nav>
  );
}
