import { useLayoutEffect, useRef } from 'react';
import { Dialog } from '@/components/Dialog';
import { formatTime } from '@/lib/format';
import type { ConsoleController } from '../hooks/useConsole';
import { summariseChoiceSections } from '../logic/limits';
import { useTick } from './Countdown';

/* ------------------------------------------------------------------ pause */

function ServerTime({ c }: { c: ConsoleController }) {
  useTick(1000);
  return <>{formatTime(c.clock.nowIso())}</>;
}

/** Blocking overlay while an invigilator has paused the attempt. The timer is frozen; nothing can be changed. */
export function PauseOverlay({ c }: { c: ConsoleController }) {
  return (
    <Dialog open={c.paused} onClose={() => undefined} dismissible={false} title="Paused by the invigilator" width={480} className="cbt-dlg cbt-pause">
      <div className="cbt-dlg" role="alert">
        <p>Your exam is paused. The timer is stopped, and you cannot answer or move between questions until the invigilator resumes it.</p>
        <p>Please stay on this page. It continues by itself; there is nothing you need to click.</p>
        <p className="cbt-pause-time">
          Server time <strong><ServerTime c={c} /></strong>
          {c.pausedAt && <> · paused at {formatTime(c.pausedAt)}</>}
        </p>
        {c.saveStatus.unsynced > 0 && (
          <p className="cbt-warn" role="status">
            {c.saveStatus.unsynced} {c.saveStatus.unsynced === 1 ? 'answer is' : 'answers are'} kept on this device and not yet confirmed by the server. {c.saveStatus.unsynced === 1 ? 'It' : 'They'} will be sent when the exam resumes.
          </p>
        )}
      </div>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ section choice */

/** Selection screen shown while the paper has optional sections the student must choose between. */
export function ChoiceScreen({ c, canDefer }: { c: ConsoleController; canDefer: boolean }) {
  const choice = c.choice!;
  const summaries = summariseChoiceSections(c.paper!, choice.sections);
  const { pick, busy, error } = c.choiceState;
  const want = choice.choose;
  const ready = pick.length === want;

  return (
    <div className="cbt-choice">
      <h1>Choose your sections</h1>
      <p>
        This paper has optional sections. <strong>Choose {want}</strong> of the {choice.sections.length} listed below. Only the sections you
        choose are part of your paper and are marked.
      </p>
      <p className="cbt-warn" role="note">Your choice is final. You cannot change it after you confirm.</p>
      <ul className="cbt-choice-list" aria-label={`Choose ${want} sections`}>
        {summaries.map((s) => {
          const on = pick.includes(s.id);
          return (
            <li key={s.id}>
              <label className="cbt-opt" data-selected={on}>
                <input type={want === 1 ? 'radio' : 'checkbox'} name="choice" checked={on} disabled={busy} onChange={() => c.togglePick(s.id)} />
                <span className="cbt-opt-body">
                  <strong>{s.title}</strong>
                  <span className="cbt-choice-meta">{s.questions} {s.questions === 1 ? 'question' : 'questions'} · up to {s.marks} marks</span>
                </span>
              </label>
            </li>
          );
        })}
      </ul>
      <p className="cbt-choice-count" role="status">{pick.length} of {want} chosen</p>
      {error && <p className="cbt-err" role="alert">{error}</p>}
      <div className="cbt-choice-actions">
        {canDefer && (
          <button type="button" className="cbt-dlg-btn" disabled={busy} onClick={() => c.setChoiceOpen(false)}>Decide later</button>
        )}
        <button type="button" className="cbt-dlg-btn is-primary" disabled={!ready || busy} onClick={() => c.setDialog('choice-confirm')}>
          {busy ? 'Saving…' : `Choose ${want} section${want === 1 ? '' : 's'}`}
        </button>
      </div>
    </div>
  );
}

export function ChoiceConfirmDialog({ c }: { c: ConsoleController }) {
  const titles = (c.choice?.sections ?? []).filter((s) => c.choiceState.pick.includes(s.id)).map((s) => s.title);
  return (
    <Dialog open={c.dialog === 'choice-confirm'} onClose={() => !c.choiceState.busy && c.setDialog(null)} dismissible={!c.choiceState.busy} title="Confirm your sections" width={480} className="cbt-dlg"
      footer={
        <>
          <button type="button" className="cbt-dlg-btn" disabled={c.choiceState.busy} onClick={() => c.setDialog(null)}>Go back</button>
          <button type="button" className="cbt-dlg-btn is-primary" disabled={c.choiceState.busy} onClick={() => void c.confirmChoice()}>
            {c.choiceState.busy ? 'Saving…' : 'Confirm — this is final'}
          </button>
        </>
      }>
      <div className="cbt-dlg">
        <p>You are choosing:</p>
        <ul className="cbt-rules">{titles.map((t) => <li key={t}><strong>{t}</strong></li>)}</ul>
        <p><strong>This cannot be undone.</strong> The other optional sections will be removed from your paper.</p>
      </div>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ announcements */

/** Newest unseen invigilator message; stays until dismissed. */
export function AnnouncementBar({ c }: { c: ConsoleController }) {
  const unseen = c.unseenAnnouncements;
  const ref = useRef<HTMLDivElement>(null);
  const shown = unseen.length > 0;
  // The time-warning banner floats at the top of the question area; keep it below this bar.
  useLayoutEffect(() => {
    const el = ref.current;
    const host = el?.parentElement;
    if (!el || !host) return;
    const apply = () => host.style.setProperty('--announce-h', `${el.offsetHeight}px`);
    apply();
    const ro = new ResizeObserver(apply);
    ro.observe(el);
    return () => {
      ro.disconnect();
      host.style.removeProperty('--announce-h');
    };
  }, [shown]);
  if (!shown) return null;
  const latest = unseen[unseen.length - 1];
  return (
    <div role="alert" className="cbt-announce" ref={ref}>
      <span className="cbt-announce-tag">Invigilator</span>
      <span className="cbt-banner-text">{latest.message}{unseen.length > 1 ? ` (+${unseen.length - 1} more)` : ''}</span>
      <button type="button" onClick={() => c.markAnnouncementsSeen(unseen.map((a) => a.id))} aria-label="Dismiss announcement">Dismiss</button>
    </div>
  );
}

export function AnnouncementsDialog({ c }: { c: ConsoleController }) {
  const list = [...c.announcements].reverse();
  return (
    <Dialog open={c.dialog === 'announcements'} onClose={() => c.setDialog(null)} title="Messages from the invigilator" width={560} className="cbt-dlg"
      footer={<button type="button" className="cbt-dlg-btn is-primary" onClick={() => c.setDialog(null)}>Back to the exam</button>}>
      <div className="cbt-dlg">
        {list.length === 0 ? <p>No messages.</p> : (
          <ul className="cbt-announce-list">
            {list.map((a) => (
              <li key={String(a.id)}>
                <time dateTime={a.created_at}>{formatTime(a.created_at)}</time>
                <p>{a.message}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ attempt over with unconfirmed answers */

export function CloseNoticeDialog({ c }: { c: ConsoleController }) {
  const n = c.closeNotice;
  return (
    <Dialog open={!!n} onClose={() => undefined} dismissible={false} title="Your attempt has ended" width={500} className="cbt-dlg"
      footer={<button type="button" className="cbt-dlg-btn is-primary" onClick={c.confirmCloseNotice}>View receipt</button>}>
      <div className="cbt-dlg" role="alert">
        {n && (
          <>
            <p className="cbt-err">
              <strong>{n.unsynced} {n.unsynced === 1 ? 'answer was' : 'answers were'} not confirmed by the server</strong> and may not be part of your submission.
            </p>
            <p>The time ended (or the attempt was closed) before {n.unsynced === 1 ? 'it' : 'they'} could be saved. Your receipt shows exactly what the server recorded. If something is missing, tell your invigilator.</p>
          </>
        )}
      </div>
    </Dialog>
  );
}

