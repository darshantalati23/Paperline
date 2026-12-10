/** Small shared pieces for the editors: icons, save status, popover menu. */
import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import type { SaveState } from '../useQuestionDraft';

export function Icon({ d, size = 14 }: { d: string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}
export const ICONS = {
  up: 'M3 10l5-5 5 5',
  down: 'M3 6l5 5 5-5',
  plus: 'M8 3v10M3 8h10',
  x: 'M3.5 3.5l9 9M12.5 3.5l-9 9',
  image: 'M2.5 3.5h11v9h-11zM2.5 11l3.5-3.5 3 3 2-2 2.5 2.5M10.5 6.2v.01',
  grip: 'M6 4v.01M6 8v.01M6 12v.01M10 4v.01M10 8v.01M10 12v.01',
  chevronR: 'M6 3l5 5-5 5',
  chevronD: 'M3 6l5 5 5-5',
  pin: 'M6 2.5h4l-.7 4 2.2 2.5h-7l2.2-2.5zM8 9v4.5',
  more: 'M3.5 8v.01M8 8v.01M12.5 8v.01',
  warn: 'M8 2.5l6 10.5H2zM8 7v3M8 11.6v.01',
};

export function SaveStatus({
  state,
  error,
  onRetry,
  onReload,
}: {
  state: SaveState;
  error?: string | null;
  onRetry?: () => void;
  onReload?: () => void;
}) {
  if (state === 'conflict') {
    return (
      <span className="au-status au-status-error" role="alert">
        Changed elsewhere; your edits are not saved.
        <button type="button" className="btn btn-sm" onClick={onReload}>Reload latest</button>
      </span>
    );
  }
  if (state === 'error') {
    return (
      <span className="au-status au-status-error" role="alert" title={error ?? undefined}>
        Couldn&rsquo;t save
        <button type="button" className="btn btn-sm" onClick={onRetry}>Retry</button>
      </span>
    );
  }
  const text = state === 'saving' ? 'Saving…' : state === 'dirty' ? 'Unsaved changes' : state === 'saved' ? 'Saved' : '';
  return (
    <span className={`au-status ${state === 'saved' ? 'au-status-saved' : 'au-status-dirty'}`} role="status" aria-live="polite">
      {text}
    </span>
  );
}

/** Minimal accessible action menu (button + menu of items). */
export function Menu({
  label,
  children,
  trigger,
  align = 'left',
}: {
  label: string;
  children: (close: () => void) => ReactNode;
  trigger?: ReactNode;
  align?: 'left' | 'right';
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const id = useId();
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false);
        ref.current?.querySelector<HTMLElement>('button[aria-haspopup]')?.focus();
      }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        const items = Array.from(ref.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);
        const i = items.indexOf(document.activeElement as HTMLElement);
        const next = e.key === 'ArrowDown' ? (i + 1) % items.length : (i - 1 + items.length) % items.length;
        items[next]?.focus();
        e.preventDefault();
      }
    };
    document.addEventListener('mousedown', onDoc);
    document.addEventListener('keydown', onKey);
    ref.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
    return () => {
      document.removeEventListener('mousedown', onDoc);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);
  return (
    <div ref={ref} className="relative inline-block">
      <button
        type="button"
        className="btn btn-sm btn-quiet"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        aria-label={label}
        onClick={() => setOpen((o) => !o)}
      >
        {trigger ?? <Icon d={ICONS.more} />}
      </button>
      {open && (
        <div
          id={id}
          role="menu"
          aria-label={label}
          className={`absolute z-30 mt-1 min-w-[190px] rounded-[5px] border border-line-strong bg-white py-1 ${align === 'right' ? 'right-0' : 'left-0'}`}
          style={{ boxShadow: 'var(--shadow-overlay)' }}
        >
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  );
}

export function MenuItem({ onSelect, danger, disabled, children }: { onSelect: () => void; danger?: boolean; disabled?: boolean; children: ReactNode }) {
  return (
    <button
      type="button"
      role="menuitem"
      disabled={disabled}
      className={`block w-full px-3 py-1.5 text-left text-sm hover:bg-wash focus-visible:bg-wash disabled:opacity-50 ${danger ? 'text-danger' : ''}`}
      onClick={onSelect}
    >
      {children}
    </button>
  );
}

/** Plain-language list of reorder/remove buttons used by row editors. */
export function RowButtons({
  index,
  count,
  onMove,
  onRemove,
  noun,
  canRemove = true,
}: {
  index: number;
  count: number;
  onMove?: (to: number) => void;
  onRemove?: () => void;
  noun: string;
  canRemove?: boolean;
}) {
  return (
    <span className="inline-flex gap-0.5">
      {onMove && (
        <>
          <button type="button" className="btn btn-quiet btn-icon" aria-label={`Move ${noun} up`} disabled={index === 0} onClick={() => onMove(index - 1)}>
            <Icon d={ICONS.up} />
          </button>
          <button type="button" className="btn btn-quiet btn-icon" aria-label={`Move ${noun} down`} disabled={index === count - 1} onClick={() => onMove(index + 1)}>
            <Icon d={ICONS.down} />
          </button>
        </>
      )}
      {onRemove && (
        <button type="button" className="btn btn-quiet btn-icon" aria-label={`Remove ${noun}`} disabled={!canRemove} onClick={onRemove}>
          <Icon d={ICONS.x} />
        </button>
      )}
    </span>
  );
}

export function arrayMove<T>(list: T[], from: number, to: number): T[] {
  const copy = list.slice();
  const [item] = copy.splice(from, 1);
  copy.splice(to, 0, item);
  return copy;
}
