import { useState } from 'react';
import { errorMessage } from '@/lib/api';
import { formatDateTime } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { liveApi } from '../client';

const MAX = 500;

/** Broadcast messages shown to students inside the console; append-only. */
export function Announcements({ examId, closed }: { examId: string; closed: boolean }) {
  const list = useResource(() => liveApi.announcements(examId), [examId]);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);

  const send = async () => {
    const message = text.trim();
    if (!message) return;
    setBusy(true);
    setError(null);
    setSent(false);
    try {
      await liveApi.announce(examId, message);
      setText('');
      setSent(true);
      await list.reload();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  const items = [...(list.data?.announcements ?? [])].reverse();
  return (
    <details className="ops-block ops-details">
      <summary>
        <span className="font-medium">Announcements</span>
        <span className="text-xs text-mute"> · {list.data ? `${items.length} sent` : 'loading'}</span>
      </summary>
      <div className="ops-announce mt-2">
        <div className="field">
          <label className="field-label" htmlFor="ann-text">Message to every student currently in the examination</label>
          <textarea id="ann-text" className="textarea" rows={2} maxLength={MAX} value={text} disabled={closed} onChange={(e) => { setText(e.target.value); setSent(false); }} placeholder="e.g. Five minutes have been added for the whole room." />
          <span className="field-hint tabular" aria-live="polite">{text.length}/{MAX}. Messages cannot be edited or withdrawn. Students see them in the console at their next heartbeat (about 15 s).</span>
        </div>
        <div className="ops-row">
          <button type="button" className="btn btn-primary" disabled={busy || closed || text.trim() === ''} onClick={() => void send()}>{busy ? 'Sending…' : 'Send announcement'}</button>
          {sent && <span className="text-sm text-success" role="status">Sent.</span>}
          {closed && <span className="text-sm text-soft">The examination is closed.</span>}
        </div>
        {error && <div className="notice notice-danger mt-2" role="alert">{error}</div>}
        {list.error && <div className="notice notice-danger mt-2" role="alert">{list.error}</div>}
        {items.length === 0 ? (
          <p className="mt-2 text-sm text-soft">{list.loading ? 'Loading…' : 'No announcements sent yet.'}</p>
        ) : (
          <ol className="ops-sent mt-2" aria-label="Sent announcements">
            {items.map((a) => (
              <li key={a.id}>
                <time dateTime={a.created_at} className="text-xs text-mute tabular">{formatDateTime(a.created_at)}{a.created_by ? ` · ${a.created_by}` : ''}</time>
                <p className="text-sm">{a.message}</p>
              </li>
            ))}
          </ol>
        )}
      </div>
    </details>
  );
}
