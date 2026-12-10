import { useState } from 'react';
import { Dialog } from '@/components/Dialog';
import { ErrorNotice, Loading } from '@/components/ui';
import { formatDateTime, formatDuration } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { liveApi } from '../client';
import type { IncidentKind } from '../types';

const KIND_LABEL: Record<IncidentKind, string> = { violation: 'Tab switches', focus: 'Window focus lost', fullscreen: 'Fullscreen exits', offline: 'Offline or silent', limit: 'Limit reached' };
const TYPE_LABEL: Record<string, string> = {
  tab_hidden: 'Left the exam tab', focus_lost: 'Window lost focus', fullscreen_exit: 'Left fullscreen', client_reported_offline: 'Browser reported being offline',
  silence: 'No heartbeat or event', integrity_limit: 'Tab-switch limit exceeded',
};

/** Telemetry observations for one attempt or the whole examination. They are prompts to look, not findings. */
export function IncidentsDrawer({ examId, attemptId, studentName, open, onClose }: { examId: string; attemptId: string | null; studentName?: string; open: boolean; onClose: () => void }) {
  const { data, error, loading, reload } = useResource(() => liveApi.incidents(examId, attemptId ?? undefined), [examId, attemptId], { enabled: open });
  const [kind, setKind] = useState<IncidentKind | 'all'>('all');
  return (
    <Dialog open={open} onClose={onClose} width={560} className="ops-drawer" title={attemptId ? `Incidents: ${studentName ?? 'attempt'}` : 'Incidents in this examination'}>
      {loading && !data ? <Loading /> : error ? <ErrorNotice message={error} onRetry={() => void reload()} /> : data && (
        <>
          <p className="notice notice-info text-sm">{data.note}</p>
          <dl className="ops-stats mt-2">
            {(Object.keys(KIND_LABEL) as IncidentKind[]).map((k) => <div key={k}><dt>{KIND_LABEL[k]}</dt><dd>{data.totals[k] ?? 0}</dd></div>)}
          </dl>
          <div className="field ops-narrow-field">
            <label className="field-label" htmlFor="inc-kind">Show</label>
            <select id="inc-kind" className="select" value={kind} onChange={(e) => setKind(e.target.value as IncidentKind | 'all')}>
              <option value="all">All kinds</option>
              {(Object.keys(KIND_LABEL) as IncidentKind[]).map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
            </select>
          </div>
          {data.attempts.length === 0 ? <p className="mt-3 text-sm text-soft">No incidents were recorded.</p> : (
            <ul className="ops-incident-list mt-3">
              {data.attempts.map((a) => {
                const items = (a.incidents ?? a.items ?? []).filter((i) => kind === 'all' || i.kind === kind);
                return (
                  <li key={a.attempt_id}>
                    <h3 className="text-sm">{a.student.display_name} <span className="text-xs font-normal text-mute">{a.student.username} · {a.status === 'in_progress' ? 'in progress' : 'submitted'} · {a.violation_count} tab switches</span></h3>
                    {items.length === 0 ? <p className="text-sm text-soft">Nothing of this kind.</p> : (
                      <ol className="ops-timeline">
                        {items.map((i, idx) => (
                          <li key={`${i.at}-${idx}`}>
                            <time dateTime={i.at} className="tabular">{formatDateTime(i.at)}</time>
                            <span>
                              {TYPE_LABEL[i.type] ?? i.type}
                              {i.duration_seconds != null && <span className="text-soft"> · {formatDuration(i.duration_seconds)}</span>}
                              {typeof i.detail === 'string' && <span className="block text-xs text-soft">{i.detail}</span>}
                            </span>
                          </li>
                        ))}
                      </ol>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </>
      )}
    </Dialog>
  );
}
