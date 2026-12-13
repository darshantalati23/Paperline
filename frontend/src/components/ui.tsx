/**
 * Small shared UI primitives. They wrap the CSS classes from styles/base.css
 * with consistent accessibility wiring (labels, hints, errors).
 */

import { useId, type ReactNode, type InputHTMLAttributes, type SelectHTMLAttributes, type TextareaHTMLAttributes } from 'react';

/** `compact` hides the name entirely; `collapseOnMobile` hides it only below 640 px; `large` is the sign-in size. */
export function Wordmark({ compact = false, collapseOnMobile = false, large = false }: { compact?: boolean; collapseOnMobile?: boolean; large?: boolean }) {
  // A plain sheet with ruled lines and a folded corner: document-inspired, quiet.
  return (
    <span className={`inline-flex items-center select-none ${large ? 'gap-3' : 'gap-2'}`} aria-label="Paperline">
      <svg width={large ? 45 : 18} height={large ? 50 : 20} viewBox="0 0 18 20" aria-hidden="true">
        <path pathLength={100} d="M1.5 1.5h10l5 5v12h-15z" fill="#FBFAF7" stroke="currentColor" strokeWidth="1.2" />
        <path pathLength={100} d="M11.5 1.5v5h5" fill="none" stroke="currentColor" strokeWidth="1.2" />
        <path pathLength={100} d="M4.5 9.5h9M4.5 12.5h9M4.5 15.5h6" stroke="currentColor" strokeWidth="1.1" />
      </svg>
      {!compact && (
        <span className={`${large ? 'text-[40px] leading-none' : 'text-[15px]'} font-semibold tracking-[0.01em] ${collapseOnMobile ? 'hidden sm:inline' : ''}`}>
          Paperline
        </span>
      )}
    </span>
  );
}

interface FieldProps {
  label: ReactNode;
  hint?: ReactNode;
  error?: string | null;
  children: (ids: { id: string; describedBy?: string; invalid: boolean }) => ReactNode;
  className?: string;
}

/** Label + control + hint/error, with ids wired for screen readers. */
export function Field({ label, hint, error, children, className = '' }: FieldProps) {
  const id = useId();
  const hintId = hint ? `${id}-hint` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(' ') || undefined;
  return (
    <div className={`field ${className}`}>
      <label className="field-label" htmlFor={id}>
        {label}
      </label>
      {children({ id, describedBy, invalid: Boolean(error) })}
      {hint && (
        <span id={hintId} className="field-hint">
          {hint}
        </span>
      )}
      {error && (
        <span id={errorId} className="field-error" role="alert">
          {error}
        </span>
      )}
    </div>
  );
}

export function TextField(
  props: { label: ReactNode; hint?: ReactNode; error?: string | null } & InputHTMLAttributes<HTMLInputElement>,
) {
  const { label, hint, error, className, ...rest } = props;
  return (
    <Field label={label} hint={hint} error={error} className={className}>
      {({ id, describedBy, invalid }) => (
        <input id={id} className="input" aria-describedby={describedBy} aria-invalid={invalid || undefined} {...rest} />
      )}
    </Field>
  );
}

export function SelectField(
  props: { label: ReactNode; hint?: ReactNode; error?: string | null; children: ReactNode } & SelectHTMLAttributes<HTMLSelectElement>,
) {
  const { label, hint, error, className, children, ...rest } = props;
  return (
    <Field label={label} hint={hint} error={error} className={className}>
      {({ id, describedBy, invalid }) => (
        <select id={id} className="select" aria-describedby={describedBy} aria-invalid={invalid || undefined} {...rest}>
          {children}
        </select>
      )}
    </Field>
  );
}

export function TextAreaField(
  props: { label: ReactNode; hint?: ReactNode; error?: string | null; mono?: boolean } & TextareaHTMLAttributes<HTMLTextAreaElement>,
) {
  const { label, hint, error, className, mono, ...rest } = props;
  return (
    <Field label={label} hint={hint} error={error} className={className}>
      {({ id, describedBy, invalid }) => (
        <textarea
          id={id}
          className={`textarea ${mono ? 'mono' : ''}`}
          aria-describedby={describedBy}
          aria-invalid={invalid || undefined}
          {...rest}
        />
      )}
    </Field>
  );
}

export function Checkbox({
  label,
  checked,
  onChange,
  hint,
  disabled,
}: {
  label: ReactNode;
  checked: boolean;
  onChange: (value: boolean) => void;
  hint?: ReactNode;
  disabled?: boolean;
}) {
  const id = useId();
  return (
    <div className="flex items-start gap-2">
      <input
        id={id}
        type="checkbox"
        className="mt-[3px] shrink-0"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <label htmlFor={id} className="text-sm leading-snug">
        {label}
        {hint && <span className="block text-xs text-mute">{hint}</span>}
      </label>
    </div>
  );
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="py-10 text-center text-sm text-mute" role="status" aria-live="polite">
      {label}
    </div>
  );
}

export function ErrorNotice({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="notice notice-danger flex items-center justify-between gap-3" role="alert">
      <span>{message}</span>
      {onRetry && (
        <button type="button" className="btn btn-sm" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

/** Empty state: says what is missing and offers the next useful action. */
export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="border border-dashed border-line-strong rounded-[6px] px-6 py-8 text-center">
      <p className="font-medium">{title}</p>
      {children && <div className="mt-1 text-sm text-soft">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/** Page title row used by application pages (not by the exam console). */
export function PageHeader({
  title,
  description,
  actions,
  back,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  back?: ReactNode;
}) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        {back && <div className="mb-1 text-sm">{back}</div>}
        <h1>{title}</h1>
        {description && <p className="mt-1 text-sm text-soft">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}
