import { useState, type ReactNode } from 'react';
import type { Issue } from '@/lib/types';

/** "12 s ago", "3 min ago", "2 h ago" relative to `now` (ms, already skew-corrected). */
export function relativeTime(iso: string | null | undefined, now: number): string {
  if (!iso) return '—';
  const seconds = Math.round((now - Date.parse(iso)) / 1000);
  if (seconds < 0) return 'just now';
  if (seconds < 60) return `${seconds} s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  return `${Math.floor(seconds / 86400)} d ago`;
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/** Copies text to the clipboard; falls back to a hidden textarea where the async API is unavailable. */
export function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [state, setState] = useState<'idle' | 'done' | 'failed'>('idle');
  const copy = async () => {
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
      else {
        const area = document.createElement('textarea');
        area.value = text;
        document.body.appendChild(area);
        area.select();
        const ok = document.execCommand('copy');
        area.remove();
        if (!ok) throw new Error('copy failed');
      }
      setState('done');
    } catch {
      setState('failed');
    }
    window.setTimeout(() => setState('idle'), 2500);
  };
  return (
    <>
      <button type="button" className="btn btn-sm" onClick={() => void copy()}>
        {label}
      </button>
      <span className="text-xs text-mute" role="status" aria-live="polite">
        {state === 'done' ? 'Copied to clipboard' : state === 'failed' ? 'Copy failed — select the text manually' : ''}
      </span>
    </>
  );
}

/** Issues (errors first) as a compact list; `paths` restricts to issues under those path prefixes. */
export function IssueList({ issues, empty }: { issues: Issue[]; empty?: ReactNode }) {
  if (issues.length === 0) return empty ? <>{empty}</> : null;
  const sorted = [...issues].sort((a, b) => (a.level === b.level ? 0 : a.level === 'error' ? -1 : 1));
  return (
    <ul className="ops-issues" aria-label="Validation findings">
      {sorted.map((i, idx) => (
        <li key={`${i.code}-${i.path}-${idx}`} className={i.level === 'error' ? 'is-error' : 'is-warning'}>
          <span className={`tag ${i.level === 'error' ? 'tag-danger' : 'tag-warning'}`}>{i.level === 'error' ? 'Error' : 'Warning'}</span>
          <span>
            {i.message}
            {i.path && <code className="ops-path">{i.path}</code>}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Issues whose path equals `prefix` or lies below it (`params.rules[2]` matches `params.rules[2].when`). */
export function issuesUnder(issues: Issue[], prefix: string): Issue[] {
  return issues.filter((i) => {
    const p = i.path ?? '';
    return p === prefix || p.startsWith(`${prefix}.`) || p.startsWith(`${prefix}[`);
  });
}
