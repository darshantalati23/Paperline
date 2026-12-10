import { useEffect, useId, useRef, type ReactNode } from 'react';

/**
 * Modal dialog built on the native <dialog> element: the browser provides
 * focus trapping, Escape-to-close and an inert background, which is more
 * robust than a hand-rolled overlay.
 */
export function Dialog(props: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
  footer?: ReactNode;
  width?: number;
  /** Prevent closing with Escape / backdrop (e.g. while submitting). */
  dismissible?: boolean;
  className?: string;
}) {
  const { open, onClose, title, children, footer, width = 520, dismissible = true, className } = props;
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      className={`pl-dialog ${className ?? ''}`}
      style={{ width: `min(${width}px, calc(100vw - 24px))` }}
      onCancel={(e) => {
        e.preventDefault();
        if (dismissible) onClose();
      }}
      onClick={(e) => {
        // Click on the backdrop (the dialog element itself, outside content).
        if (dismissible && e.target === ref.current) onClose();
      }}
    >
      {open && (
        <div className="pl-dialog-inner">
          <header className="pl-dialog-header">
            <h2 id={titleId}>{title}</h2>
            {dismissible && (
              <button type="button" className="btn btn-quiet btn-icon" aria-label="Close" onClick={onClose}>
                <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
                  <path d="M2 2l10 10M12 2L2 12" stroke="currentColor" strokeWidth="1.6" />
                </svg>
              </button>
            )}
          </header>
          <div className="pl-dialog-body">{children}</div>
          {footer && <footer className="pl-dialog-footer">{footer}</footer>}
        </div>
      )}
    </dialog>
  );
}
