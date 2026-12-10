import type { SaveStatusInfo } from '../types';

/**
 * Autosave status. Always explicit text (never colour alone) plus a distinct
 * icon shape per state.
 */
export function SaveIndicator({ info, preview, onRetry }: { info: SaveStatusInfo; preview: boolean; onRetry: () => void }) {
  if (preview) {
    return (
      <span className="cbt-save" role="status">
        <span>Preview — not saved</span>
      </span>
    );
  }
  // `long` is the explanatory tail, dropped on phones where the header is tight (the full text stays in the accessible name).
  let text: string;
  let long = '';
  if (info.held) {
    text = 'Paused';
    long = info.unsynced > 0 ? ` — ${info.unsynced} not saved` : '';
  } else if (info.halted && info.unsynced > 0) {
    text = 'Not saving';
    long = ` — ${info.unsynced} unsynced`;
  } else if (info.status === 'saved') text = 'Saved';
  else if (info.status === 'saving') text = 'Saving…';
  else if (info.status === 'offline') {
    text = 'Offline';
    long = ` — ${info.unsynced} unsynced`;
  } else {
    text = 'Failed';
    long = ' — retry';
  }

  const status = info.held && info.unsynced > 0 ? 'failed' : info.status;
  const icon =
    status === 'saved' ? (
      <path d="M2 6.5l2.5 2.5L10 3" fill="none" stroke="currentColor" strokeWidth="2" />
    ) : status === 'saving' ? (
      <circle cx="6" cy="6" r="4" fill="none" stroke="currentColor" strokeWidth="2" strokeDasharray="4 3" />
    ) : status === 'offline' ? (
      <path d="M2 2l8 8M10 2l-8 8" stroke="currentColor" strokeWidth="2" />
    ) : (
      <path d="M6 1l5 10H1z" fill="currentColor" />
    );

  return (
    <span className={`cbt-save is-${status}`} role="status" aria-live="polite">
      <svg className="cbt-save-icon" viewBox="0 0 12 12" aria-hidden="true">{icon}</svg>
      <span>{text}</span>
      {long && <span className="cbt-save-long">{long}</span>}
      {(info.status === 'failed' || info.status === 'offline') && !info.halted && !info.held && (
        <button type="button" className="cbt-save-retry" onClick={onRetry}>
          Retry
        </button>
      )}
    </span>
  );
}
