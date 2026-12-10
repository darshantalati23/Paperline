import type { ConnectionInfo, ConnectionState } from '../types';

const LABEL: Record<ConnectionState, string> = { online: 'Online', idle: 'Idle', offline: 'Offline', unknown: 'No signal' };
export const CONNECTION_HELP: Record<ConnectionState, string> = {
  online: 'Heartbeat received in the last 45 s, page visible and focused.',
  idle: 'Heartbeat received, but the page is hidden or unfocused, or there was no activity for 5 minutes.',
  offline: 'No heartbeat for more than 45 s.',
  unknown: 'No heartbeat has been received (attempt finished, or the browser has not reported yet).',
};

/** Shape plus text, never colour alone: filled circle, half circle, ring with a cross, dashed ring. */
function Shape({ state }: { state: ConnectionState }) {
  const common = { width: 12, height: 12, viewBox: '0 0 12 12', 'aria-hidden': true as const, className: `ops-conn-shape is-${state}` };
  switch (state) {
    case 'online':
      return <svg {...common}><circle cx="6" cy="6" r="5" fill="currentColor" /></svg>;
    case 'idle':
      return (
        <svg {...common}>
          <circle cx="6" cy="6" r="4.6" fill="none" stroke="currentColor" strokeWidth="1.4" />
          <path d="M6 1.4a4.6 4.6 0 0 0 0 9.2z" fill="currentColor" />
        </svg>
      );
    case 'offline':
      return (
        <svg {...common}>
          <circle cx="6" cy="6" r="4.6" fill="none" stroke="currentColor" strokeWidth="1.4" />
          <path d="M3.8 3.8l4.4 4.4M8.2 3.8L3.8 8.2" stroke="currentColor" strokeWidth="1.4" />
        </svg>
      );
    default:
      return <svg {...common}><circle cx="6" cy="6" r="4.6" fill="none" stroke="currentColor" strokeWidth="1.4" strokeDasharray="2 2" /></svg>;
  }
}

export function ConnectionBadge({ info, now }: { info: ConnectionInfo | undefined; now?: number }) {
  const state = info?.state ?? 'unknown';
  let hidden = '';
  if (info?.visible === false) hidden = ' · tab hidden';
  else if (info?.focused === false) hidden = ' · window unfocused';
  const age = info?.last_heartbeat_at && now ? Math.max(0, Math.round((now - Date.parse(info.last_heartbeat_at)) / 1000)) : null;
  return (
    <span className={`ops-conn is-${state}`} title={`${LABEL[state]}: ${CONNECTION_HELP[state]}`}>
      <Shape state={state} />
      <span>
        {LABEL[state]}
        {hidden && <span className="text-xs text-mute">{hidden}</span>}
        {age != null && state !== 'unknown' && <span className="block text-xs text-mute">heartbeat {age < 60 ? `${age} s` : `${Math.floor(age / 60)} min`} ago</span>}
      </span>
    </span>
  );
}

export { LABEL as CONNECTION_LABEL };
