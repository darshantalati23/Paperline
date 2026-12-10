/** Per-student extra time. Students are identified by e-mail (the API resolves it; no lookup endpoint is needed). */
import { useCallback, useEffect, useState } from 'react';
import { ConfirmDialog } from '../builder/Dialogs';
import { ErrorNotice, Loading, TextField } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { formatDateTime } from '@/lib/format';
import { accommodationApi } from '../client';
import type { Accommodation } from '../types';

const minutesOf = (s: number) => String(Math.round(s / 60));

export function AccommodationsPanel({ examId, readOnly, hardClose, closesAt }: { examId: string; readOnly: boolean; hardClose: boolean; closesAt: string | null }) {
  const [rows, setRows] = useState<Accommodation[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [email, setEmail] = useState('');
  const [minutes, setMinutes] = useState('15');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Record<string, { minutes: string; note: string }>>({});
  const [rowError, setRowError] = useState<Record<string, string>>({});
  const [toDelete, setToDelete] = useState<Accommodation | null>(null);

  const load = useCallback(async () => {
    try {
      const list = await accommodationApi.list(examId);
      setRows(list);
      setDrafts(Object.fromEntries(list.map((a) => [a.id, { minutes: minutesOf(a.extra_seconds), note: a.note }])));
      setError(null);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, [examId]);
  useEffect(() => { void load(); }, [load]);

  const add = async () => {
    const m = Math.round(Number(minutes));
    if (!email.trim()) return setAddError('Enter the student’s e-mail address.');
    if (!(m >= 1 && m <= 1440)) return setAddError('Extra time must be between 1 and 1440 minutes.');
    setBusy(true);
    setAddError(null);
    try {
      await accommodationApi.create(examId, { email: email.trim(), extra_seconds: m * 60, note: note.trim() });
      setEmail('');
      setNote('');
      await load();
    } catch (e) {
      setAddError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const save = async (a: Accommodation) => {
    const d = drafts[a.id];
    const m = Math.round(Number(d.minutes));
    if (!(m >= 1 && m <= 1440)) return setRowError((r) => ({ ...r, [a.id]: 'Between 1 and 1440 minutes.' }));
    setRowError((r) => ({ ...r, [a.id]: '' }));
    try {
      await accommodationApi.patch(examId, a.id, { extra_seconds: m * 60, note: d.note });
      await load();
    } catch (e) {
      setRowError((r) => ({ ...r, [a.id]: errorMessage(e) }));
    }
  };
  const remove = async () => {
    if (!toDelete) return;
    const a = toDelete;
    setToDelete(null);
    try {
      await accommodationApi.remove(examId, a.id);
      await load();
    } catch (e) {
      setRowError((r) => ({ ...r, [a.id]: errorMessage(e) }));
    }
  };

  return (
    <section aria-labelledby="acc-title" className="grid gap-3">
      <h2 id="acc-title" className="text-lg font-semibold">Accommodations</h2>
      <p className="text-sm text-soft">
        Extra time for named students. It applies to attempts they start <strong>after</strong> it is saved; a running attempt is changed from the Monitor.
        {hardClose
          ? <> This examination has a <strong>hard close</strong>, so extra time never runs past {closesAt ? formatDateTime(closesAt) : 'the closing time'}.</>
          : ' Without a hard close, extra time may run past the closing time of the window.'}
      </p>
      {error ? <ErrorNotice message={error} onRetry={() => void load()} /> : !rows ? <Loading /> : (
        <div className="table-wrap">
          <table className="table">
            <caption className="sr-only">Students with extra time</caption>
            <thead><tr><th scope="col">Student</th><th scope="col" className="num">Extra minutes</th><th scope="col">Note</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
            <tbody>
              {rows.length === 0 && <tr><td colSpan={4} className="text-center text-soft">No accommodations yet.</td></tr>}
              {rows.map((a) => {
                const d = drafts[a.id] ?? { minutes: minutesOf(a.extra_seconds), note: a.note };
                const dirty = d.minutes !== minutesOf(a.extra_seconds) || d.note !== a.note;
                return (
                  <tr key={a.id}>
                    <td className="min-w-[160px]">
                      <span className="block font-medium">{a.user.display_name || a.user.username}</span>
                      <span className="block break-all text-xs text-mute">{a.user.email}</span>
                      {a.running_attempt_id && <span className="tag tag-warning mt-1">attempt running</span>}
                    </td>
                    <td className="num">
                      <input className="input !h-8 !w-20 text-right" type="number" min={1} max={1440} aria-label={`Extra minutes for ${a.user.email}`} disabled={readOnly} value={d.minutes} onChange={(e) => setDrafts((x) => ({ ...x, [a.id]: { ...d, minutes: e.target.value } }))} />
                    </td>
                    <td className="min-w-[140px]">
                      <input className="input !h-8" aria-label={`Note for ${a.user.email}`} maxLength={500} disabled={readOnly} value={d.note} onChange={(e) => setDrafts((x) => ({ ...x, [a.id]: { ...d, note: e.target.value } }))} />
                      {rowError[a.id] && <span className="block text-xs text-danger" role="alert">{rowError[a.id]}</span>}
                    </td>
                    <td>
                      {!readOnly && (
                        <div className="flex flex-col gap-1 md:flex-row md:justify-end">
                          <button type="button" className="btn btn-sm" disabled={!dirty} onClick={() => void save(a)}>Save</button>
                          <button type="button" className="btn btn-sm btn-danger" onClick={() => setToDelete(a)}>Delete</button>
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {!readOnly && (
        <form className="grid gap-3 rounded border border-line bg-sheet p-3 sm:grid-cols-[minmax(0,1fr)_120px]" onSubmit={(e) => { e.preventDefault(); void add(); }}>
          <TextField label="Student e-mail" type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="student@example.com" />
          <TextField label="Extra minutes" type="number" min={1} max={1440} value={minutes} onChange={(e) => setMinutes(e.target.value)} />
          <div className="sm:col-span-2"><TextField label="Note (optional)" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} hint="For your records, for example the arrangement agreed with the student." /></div>
          <div className="flex flex-wrap items-center gap-3 sm:col-span-2">
            <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? 'Adding…' : 'Add accommodation'}</button>
            {addError && <span className="text-sm text-danger" role="alert">{addError}</span>}
          </div>
        </form>
      )}
      <ConfirmDialog open={toDelete != null} title="Remove this accommodation?" confirmLabel="Remove" danger onClose={() => setToDelete(null)} onConfirm={() => void remove()}>
        <p>{toDelete?.user.email} will get the normal duration for attempts they start from now on. A running attempt keeps its time.</p>
      </ConfirmDialog>
    </section>
  );
}
