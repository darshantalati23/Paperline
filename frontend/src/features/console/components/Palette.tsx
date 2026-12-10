import { useEffect, useMemo, useRef, useState } from 'react';
import { useAuth } from '@/features/auth/AuthContext';
import type { ConsoleController } from '../hooks/useConsole';
import { limitText } from '../logic/limits';
import { canOpen } from '../logic/navigation';
import { countStates, paletteLabel } from '../logic/questionState';
import type { QuestionStateName } from '../types';
import { StateMarker } from './StateMarker';

const COLUMNS = 5;

const LEGEND: Array<{ state: QuestionStateName; text: string }> = [
  { state: 'answered', text: 'Answered' },
  { state: 'not_answered', text: 'Not Answered' },
  { state: 'not_visited', text: 'Not Visited' },
  { state: 'marked', text: 'Marked for Review' },
  { state: 'answered_marked', text: 'Answered & Marked for Review' },
];

export function Palette({ c }: { c: ConsoleController }) {
  const { user } = useAuth();
  const paper = c.paper!;
  const [showAll, setShowAll] = useState(false);
  const section = c.currentSection;
  const sections = showAll ? paper.sections : section ? [section] : [];
  const gridRefs = useRef<Array<HTMLButtonElement | null>>([]);

  // Flat list of the keys rendered, in order, for roving focus.
  const rendered = useMemo(() => sections.flatMap((s) => c.sectionKeysOf(s.id)), [sections, c]);
  const [focusKey, setFocusKey] = useState<string | null>(null);
  const tabKey = focusKey && rendered.includes(focusKey) ? focusKey : rendered.includes(c.currentKey ?? '') ? c.currentKey : rendered[0];

  useEffect(() => setFocusKey(null), [c.currentKey]);

  const visibleCounts = useMemo(
    () => countStates(rendered, c.stateOf),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [rendered, c.stateOf],
  );
  const unsyncedCount = rendered.filter((k) => c.responseOf(k).unsynced).length;
  const lockedCount = rendered.filter((k) => c.responseOf(k).locked).length;

  function onKeyDown(e: React.KeyboardEvent, index: number) {
    let next = index;
    if (e.key === 'ArrowRight') next = index + 1;
    else if (e.key === 'ArrowLeft') next = index - 1;
    else if (e.key === 'ArrowDown') next = index + COLUMNS;
    else if (e.key === 'ArrowUp') next = index - COLUMNS;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = rendered.length - 1;
    else return;
    e.preventDefault();
    next = Math.max(0, Math.min(rendered.length - 1, next));
    setFocusKey(rendered[next]);
    gridRefs.current[next]?.focus();
  }

  let flatIndex = -1;
  const initial = (user?.display_name || user?.username || '?').trim().charAt(0).toUpperCase();

  return (
    <aside id="cbt-panel" className={`cbt-panel ${c.paletteOpen ? 'is-open' : ''}`} aria-label="Question palette and candidate information">
      <div className="cbt-cand">
        <div className="cbt-avatar" aria-hidden="true">{initial}</div>
        <div>
          <div className="cbt-cand-name">{user?.display_name ?? user?.username ?? 'Candidate'}</div>
          <div className="cbt-cand-sub">{user?.email ?? user?.username}</div>
          {c.attemptNumber > 1 && <div className="cbt-cand-note">Attempt {c.attemptNumber}</div>}
          {c.extraSeconds > 0 && <div className="cbt-cand-note">+{Math.round(c.extraSeconds / 60)} min extra time</div>}
          {c.adjustSeconds !== 0 && (
            <div className="cbt-cand-note">Time adjusted by the invigilator: {c.adjustSeconds > 0 ? '+' : '-'}{Math.max(1, Math.round(Math.abs(c.adjustSeconds) / 60))} min</div>
          )}
        </div>
      </div>

      <div className="cbt-legend">
        <ul aria-label="Question status legend">
          {LEGEND.map((l) => (
            <li key={l.state}>
              <StateMarker state={l.state}>{visibleCounts[l.state]}</StateMarker>
              <span>{l.text}</span>
            </li>
          ))}
        </ul>
        <div className="cbt-legend-extra">
          <span><i className="cbt-dot" aria-hidden="true" /> Not yet saved to the server{unsyncedCount ? ` (${unsyncedCount})` : ''}</span>
          {c.policies?.navigation.lock_on_commit && (
            <span><i className="cbt-lockbar" aria-hidden="true" /> Locked answer{lockedCount ? ` (${lockedCount})` : ''}</span>
          )}
        </div>
      </div>

      <div className="cbt-palette-scroll">
        {sections.map((s) => {
          const keys = c.sectionKeysOf(s.id);
          const sectionLimit = c.limits.find((l) => l.nodeId === s.id);
          const groups: Array<{ id: string; title: string | null; keys: string[] }> = [];
          const direct = keys.filter((k) => !paper.questions[k].subsection_id);
          if (direct.length) groups.push({ id: 'direct', title: s.subsections.length ? 'General' : null, keys: direct });
          for (const sub of s.subsections) {
            const ks = keys.filter((k) => paper.questions[k].subsection_id === sub.id);
            if (ks.length) groups.push({ id: sub.id, title: sub.title, keys: ks });
          }
          return (
            <section key={s.id} aria-label={`${s.title} questions`}>
              <div className="cbt-pal-head">
                <h2 className="cbt-pal-title">{s.title}</h2>
                {s === sections[0] && paper.sections.length > 1 && (
                  <button type="button" className="cbt-pal-all" onClick={() => setShowAll((v) => !v)} aria-pressed={showAll}>
                    {showAll ? 'Current section' : 'All sections'}
                  </button>
                )}
              </div>
              {sectionLimit && <p className="cbt-pal-limit">{limitText(sectionLimit, 'this section')}</p>}
              {groups.map((g) => (
                <div key={g.id}>
                  {g.title && <h3 className="cbt-pal-sub">{g.title}</h3>}
                  {(() => {
                    const subLimit = c.limits.find((l) => l.nodeId === g.id);
                    return subLimit ? <p className="cbt-pal-limit">{limitText(subLimit, 'this part')}</p> : null;
                  })()}
                  <div className="cbt-grid" role="grid" aria-label={g.title ?? `${s.title} questions`}>
                    {chunk(g.keys, COLUMNS).map((row, r) => (
                      <div role="row" key={r} style={{ display: 'contents' }}>
                        {row.map((k) => {
                          flatIndex++;
                          const idx = flatIndex;
                          const q = paper.questions[k];
                          const st = c.stateOf(k);
                          const resp = c.responseOf(k);
                          const openable = !!c.navCtx && canOpen(c.navCtx, k);
                          const current = k === c.currentKey;
                          return (
                            <span role="gridcell" key={k} style={{ display: 'contents' }}>
                              <button
                                type="button"
                                ref={(el) => {
                                  gridRefs.current[idx] = el;
                                }}
                                className={`cbt-pal-btn cbt-st cbt-st--${st} ${resp.unsynced ? 'is-unsynced' : ''} ${resp.locked ? 'is-locked' : ''}`}
                                aria-label={paletteLabel(q.number, st, { current, locked: resp.locked, unsynced: resp.unsynced, unavailable: !openable, viewOnly: c.lockOf(k)?.reason === 'read_only' || c.lockOf(k)?.reason === 'expired' })}
                                aria-current={current ? 'true' : undefined}
                                aria-disabled={!openable}
                                tabIndex={k === tabKey ? 0 : -1}
                                onFocus={() => setFocusKey(k)}
                                onKeyDown={(e) => onKeyDown(e, idx)}
                                onClick={() => openable && void c.openQuestion(k)}
                              >
                                {q.number}
                              </button>
                            </span>
                          );
                        })}
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </section>
          );
        })}
      </div>
    </aside>
  );
}

function chunk<T>(arr: T[], n: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < arr.length; i += n) out.push(arr.slice(i, i + n));
  return out;
}
