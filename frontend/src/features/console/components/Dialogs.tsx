import { Dialog } from '@/components/Dialog';
import { Markdown } from '@/components/Markdown';
import { formatDuration } from '@/lib/format';
import type { ConsoleController } from '../hooks/useConsole';
import { countStates } from '../logic/questionState';
import { StateMarker } from './StateMarker';

/* ------------------------------------------------------------------ instructions */

const NAV_TEXT = {
  free: 'You may move between any questions in the sections that are open, in any order.',
  sequential_sections: 'Sections must be attempted in order. After you finish a section you cannot return to it.',
  forward_only: 'You can only move forward. Once you move past a question you cannot return to it.',
} as const;

export function InstructionsDialog({ c }: { c: ConsoleController }) {
  const state = c.state!;
  const p = state.exam.policies;
  const t = state.exam.timing;
  const sec = c.currentSection;
  const sub = sec?.subsections.find((s) => s.id === c.currentQuestion?.subsection_id);
  const limit = c.integrityLimit?.tab_switch_limit ?? p.integrity.tab_switch_limit;

  return (
    <Dialog open={c.dialog === 'instructions'} onClose={() => c.setDialog(null)} title="Instructions" width={760} className="cbt-dlg"
      footer={<button type="button" className="cbt-dlg-btn is-primary" onClick={() => c.setDialog(null)}>Back to the exam</button>}>
      <div className="cbt-dlg">
        {state.exam.instructions_md && <Markdown source={state.exam.instructions_md} />}
        {sec?.instructions_md && (<><h3>{sec.title}</h3><Markdown source={sec.instructions_md} /></>)}
        {sub?.instructions_md && (<><h3>{sub.title}</h3><Markdown source={sub.instructions_md} /></>)}

        <h3>Question status</h3>
        <ul className="cbt-rules" style={{ listStyle: 'none', paddingLeft: 0 }}>
          <li><StateMarker state="not_visited" /> Not Visited: you have not opened this question yet.</li>
          <li><StateMarker state="not_answered" /> Not Answered: you opened it but have no saved answer.</li>
          <li><StateMarker state="answered" /> Answered: you have an answer, and it will be evaluated.</li>
          <li><StateMarker state="marked" /> Marked for Review: flagged to come back to, with no answer.</li>
          <li><StateMarker state="answered_marked" /> Answered &amp; Marked for Review: it has an answer and is also flagged. It <strong>will be evaluated</strong> like an answered question.</li>
        </ul>

        <h3>Saving your answers</h3>
        <ul className="cbt-rules">
          <li>Answers are saved automatically as you choose or type; the header shows <strong>Saving…</strong>, <strong>Saved</strong>, <strong>Offline</strong> or <strong>Failed</strong>.</li>
          <li><em>Save &amp; Next</em> makes sure your answer has reached the server before moving on. <em>Clear Response</em> removes your answer.</li>
          <li>If your connection drops, answers are kept on this device and sent when it returns. A dot on a palette button marks an answer not yet saved to the server.</li>
        </ul>

        <h3>Navigation</h3>
        <ul className="cbt-rules">
          <li>{NAV_TEXT[p.navigation.mode]}</li>
          {p.navigation.lock_on_commit && <li><strong>Save &amp; Next locks your answer.</strong> A locked answer cannot be changed afterwards.</li>}
          {c.sectional && <li>Each section has its own time window. When it ends you move on automatically; unused time does not carry over. You may finish a section early, but cannot return to it.</li>}
        </ul>

        <h3>Timing</h3>
        <ul className="cbt-rules">
          <li>{t.duration_seconds ? `Total duration: ${formatDuration(t.effective_duration_seconds ?? t.duration_seconds)}.` : 'This exam has no fixed duration.'} The countdown follows the server clock, not your device clock.</li>
          <li>When time ends, your attempt is submitted automatically.</li>
        </ul>

        <h3>Fair-use rule</h3>
        <ul className="cbt-rules">
          <li>Leaving this tab or window is recorded. {limit > 0 ? `You may leave ${limit} time${limit === 1 ? '' : 's'}; ` : ''}{p.integrity.on_exceed === 'auto_submit' ? 'beyond that your attempt is submitted automatically.' : 'beyond that the events are flagged for review.'}</li>
          <li>No camera or microphone is used.</li>
          {p.calculator !== 'none' && <li>An on-screen {p.calculator} calculator is available from the header. No other calculator is permitted.</li>}
        </ul>
      </div>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ submit */

export function SubmitDialogs({ c }: { c: ConsoleController }) {
  const paper = c.paper!;
  const rows = paper.sections.map((s) => ({ s, counts: countStates(c.sectionKeysOf(s.id), c.stateOf) }));
  const total = rows.reduce(
    (a, r) => ({
      answered: a.answered + r.counts.answered,
      not_answered: a.not_answered + r.counts.not_answered,
      marked: a.marked + r.counts.marked,
      answered_marked: a.answered_marked + r.counts.answered_marked,
      not_visited: a.not_visited + r.counts.not_visited,
    }),
    { answered: 0, not_answered: 0, marked: 0, answered_marked: 0, not_visited: 0 },
  );
  const unsynced = c.saveStatus.unsynced;
  const sub = c.submitState;

  return (
    <>
      <Dialog open={c.dialog === 'submit'} onClose={() => c.setDialog(null)} title="Submit test — summary" width={720} className="cbt-dlg"
        footer={
          <>
            <button type="button" className="cbt-dlg-btn" onClick={() => c.setDialog(null)}>Return to the exam</button>
            <button type="button" className="cbt-dlg-btn is-primary" onClick={() => c.setDialog('submit-final')}>Continue to submit</button>
          </>
        }>
        <div className="cbt-dlg">
          {unsynced > 0 && (
            <p className="cbt-warn" role="alert">
              {unsynced} {unsynced === 1 ? 'answer has' : 'answers have'} not reached the server yet. We will try to send {unsynced === 1 ? 'it' : 'them'} when you submit; stay online until you see the receipt.
            </p>
          )}
          <div className="cbt-dlg-scroll">
            <table>
              <caption className="sr-only">Question status by section</caption>
              <thead>
                <tr>
                  <th scope="col">Section</th>
                  <th scope="col">Answered</th>
                  <th scope="col">Not answered</th>
                  <th scope="col">Marked for review</th>
                  <th scope="col">Answered &amp; marked</th>
                  <th scope="col">Not visited</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(({ s, counts }) => (
                  <tr key={s.id}>
                    <th scope="row" style={{ textAlign: 'left', background: 'transparent' }}>{s.title}</th>
                    <td>{counts.answered}</td>
                    <td>{counts.not_answered}</td>
                    <td>{counts.marked}</td>
                    <td>{counts.answered_marked}</td>
                    <td>{counts.not_visited}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <td>Total</td>
                  <td>{total.answered}</td>
                  <td>{total.not_answered}</td>
                  <td>{total.marked}</td>
                  <td>{total.answered_marked}</td>
                  <td>{total.not_visited}</td>
                </tr>
              </tfoot>
            </table>
          </div>
          <p style={{ marginTop: 10 }}>Questions that are answered and marked for review are evaluated. Marked questions without an answer are not.</p>
        </div>
      </Dialog>

      <Dialog open={c.dialog === 'submit-final'} onClose={() => !sub.busy && c.setDialog(null)} dismissible={!sub.busy} title="Submit your test?" width={480} className="cbt-dlg"
        footer={
          <>
            <button type="button" className="cbt-dlg-btn" disabled={sub.busy} onClick={() => c.setDialog(null)}>No, go back</button>
            {sub.unsynced > 0 ? (
              <button type="button" className="cbt-dlg-btn" disabled={sub.busy} onClick={() => void c.finalizeSubmit({ force: true })}>Submit anyway</button>
            ) : null}
            <button type="button" className="cbt-dlg-btn is-danger" disabled={sub.busy} onClick={() => void c.finalizeSubmit()}>
              {sub.busy ? 'Submitting…' : sub.error ? 'Try again' : 'Yes, submit final answers'}
            </button>
          </>
        }>
        <div className="cbt-dlg">
          <p><strong>This cannot be undone.</strong> After you submit you cannot change any answer.</p>
          {sub.unsynced > 0 && (
            <p className="cbt-err" role="alert">
              {sub.unsynced} {sub.unsynced === 1 ? 'answer is' : 'answers are'} still not saved to the server (check your connection). Submitting now may lose {sub.unsynced === 1 ? 'it' : 'them'}.
            </p>
          )}
          {sub.error && <p className="cbt-err" role="alert">{sub.error}</p>}
        </div>
      </Dialog>
    </>
  );
}

/* ------------------------------------------------------------------ section finish */

export function FinishSectionDialog({ c }: { c: ConsoleController }) {
  const sec = c.paper?.sections.find((s) => s.id === c.finishSectionId);
  return (
    <Dialog open={c.dialog === 'finish-section'} onClose={() => c.setDialog(null)} title={`Finish ${sec?.title ?? 'this section'}?`} width={460} className="cbt-dlg"
      footer={
        <>
          <button type="button" className="cbt-dlg-btn" onClick={() => c.setDialog(null)}>Stay in this section</button>
          <button type="button" className="cbt-dlg-btn is-primary" onClick={() => void c.confirmFinishSection()}>Finish section</button>
        </>
      }>
      <p className="cbt-dlg">
        You are on the last question of this section. Once you finish it you <strong>cannot return</strong> to {sec?.title ?? 'it'}
        {c.sectional ? ', and the next section starts at its scheduled time' : ''}.
      </p>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ time up */

export function TimeUpDialog({ c }: { c: ConsoleController }) {
  return (
    <Dialog open={c.dialog === 'time-up'} onClose={() => undefined} dismissible={false} title="Time is up" width={440} className="cbt-dlg">
      <div className="cbt-dlg" role="alert">
        <p>Your time has ended. Saving your last answers and submitting your attempt…</p>
        {c.submitState.error && <p className="cbt-err">{c.submitState.error} Retrying automatically.</p>}
      </div>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ session takeover */

export function SessionDialog({ c }: { c: ConsoleController }) {
  return (
    <Dialog open={c.sessionLost} onClose={() => undefined} dismissible={false} title="This attempt is open in another window or device" width={500} className="cbt-dlg"
      footer={<button type="button" className="cbt-dlg-btn is-primary" onClick={() => void c.takeOver()}>Take over here</button>}>
      <div className="cbt-dlg">
        <p>Only one window can answer at a time, so nothing you do here is being saved right now.</p>
        <p>Choose <strong>Take over here</strong> to continue in this window. The other window will stop saving.</p>
        {c.saveStatus.unsynced > 0 && <p className="cbt-warn">{c.saveStatus.unsynced} unsaved {c.saveStatus.unsynced === 1 ? 'answer is' : 'answers are'} kept on this device and will be sent after you take over.</p>}
        {c.takeoverError && <p className="cbt-err" role="alert">{c.takeoverError}</p>}
      </div>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ integrity */

export function IntegrityDialog({ c }: { c: ConsoleController }) {
  const n = c.integrityNotice;
  const over = !!n && n.violation_count > n.limit;
  return (
    <Dialog open={!!n} onClose={c.dismissIntegrity} title="You left the exam window" width={460} className="cbt-dlg"
      footer={<button type="button" className="cbt-dlg-btn is-primary" onClick={c.dismissIntegrity}>I understand — return to the exam</button>}>
      <div className="cbt-dlg" role="alert">
        {n && (
          <>
            <p>Switching tabs or windows during the exam is recorded.</p>
            <p><strong>{Math.min(n.violation_count, n.limit)} of {n.limit}</strong> permitted tab switches used{over ? ` (you have now switched ${n.violation_count} times)` : ''}.</p>
            {over && <p className="cbt-warn">You have exceeded the permitted number. This has been recorded for review.</p>}
          </>
        )}
      </div>
    </Dialog>
  );
}
