import { Dialog } from '@/components/Dialog';
import { ErrorNotice, Loading } from '@/components/ui';
import { formatTime } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { liveApi } from '../client';
import type { MonitorRow } from '../types';

const KIND_LABEL: Record<string, string> = {
  attempt_started: 'Attempt started', attempt_resumed: 'Attempt resumed', session_takeover: 'Session taken over by another browser',
  question_enter: 'Opened a question', question_exit: 'Left a question', response_changed: 'Answer changed', response_cleared: 'Answer cleared',
  review_changed: 'Mark-for-review changed', answer_locked: 'Answer locked', section_enter: 'Entered a section', section_finished: 'Finished a section',
  visibility_hidden: 'Left the exam tab', integrity_limit: 'Tab-switch limit exceeded', submitted: 'Submitted', expired: 'Time expired',
  force_submitted: 'Force-submitted by an administrator', client_offline: 'Browser went offline', client_online: 'Browser back online',
  instructions_opened: 'Opened the instructions', calculator_opened: 'Opened the calculator',
};
const NOTABLE = new Set(['visibility_hidden', 'integrity_limit', 'session_takeover', 'force_submitted', 'expired', 'client_offline']);

function detail(payload: Record<string, unknown>): string {
  const parts: string[] = [];
  if (typeof payload.duration_ms === 'number') parts.push(`away ${Math.round(payload.duration_ms / 1000)} s`);
  if (payload.count != null && payload.limit != null) parts.push(`${payload.count} of ${payload.limit} allowed`);
  if (typeof payload.reason === 'string') parts.push(payload.reason);
  return parts.join(' · ');
}

/** Event timeline of one attempt, docked to the right edge. */
export function EventDrawer({ row, onClose }: { row: MonitorRow | null; onClose: () => void }) {
  const { data, error, loading, reload } = useResource(() => liveApi.events(row!.attempt_id), [row?.attempt_id], { enabled: Boolean(row) });
  return (
    <Dialog open={Boolean(row)} onClose={onClose} title={row ? `Timeline: ${row.student.display_name}` : 'Timeline'} width={460} className="ops-drawer">
      {loading && !data ? <Loading /> : error ? <ErrorNotice message={error} onRetry={() => void reload()} /> : data && (
        <>
          <p className="ops-hint">Server-recorded events in time order ({data.events.length}). Times are in your timezone.</p>
          {data.events.length === 0 ? <p className="text-sm">No events recorded.</p> : (
            <ol className="ops-timeline">
              {data.events.map((e) => (
                <li key={e.id} className={NOTABLE.has(e.kind) ? 'is-notable' : ''}>
                  <time dateTime={e.server_ts} className="tabular">{formatTime(e.server_ts)}</time>
                  <span>
                    {KIND_LABEL[e.kind] ?? e.kind}
                    {e.question_key && <span className="text-mute"> · {e.question_key}</span>}
                    {detail(e.payload) && <span className="block text-xs text-soft">{detail(e.payload)}</span>}
                  </span>
                </li>
              ))}
            </ol>
          )}
        </>
      )}
    </Dialog>
  );
}
