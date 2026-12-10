import type { ReactNode } from 'react';
import { ErrorNotice, Loading } from '@/components/ui';
import type { ApiError } from '@/lib/api';

export function Stat({ label, children, note }: { label: string; children: ReactNode; note?: ReactNode }) {
  return (
    <div className="stu-stat">
      <dt>{label}</dt>
      <dd className="tabular">{children}</dd>
      {note && <p className="stu-stat-note">{note}</p>}
    </div>
  );
}

/** A small definition line shown under a figure or table. */
export function Definition({ children }: { children: ReactNode }) {
  return <p className="stu-defn">{children}</p>;
}

export function Notice({ tone = 'info', title, children }: { tone?: 'info' | 'warning'; title?: string; children?: ReactNode }) {
  return (
    <div className={`notice notice-${tone} stu-notice`} role="note">
      {title && <p className="font-medium">{title}</p>}
      {children && <div className={title ? 'mt-1' : undefined}>{children}</div>}
    </div>
  );
}

export function NotReleased({ what, error }: { what: string; error?: ApiError | null }) {
  const required = (error?.details as { required?: string | string[] } | undefined)?.required;
  const list = Array.isArray(required) ? required.join(', ') : required;
  return (
    <div className="notice notice-info" role="status">
      <p className="font-medium">{what} has not been released yet.</p>
      <p className="mt-1">
        The administrators decide when each part of the results becomes visible. It will appear here without further action from you.
        {list ? ` (Needs: ${list}.)` : ''}
      </p>
    </div>
  );
}

/** Loading, error and not-released handling shared by every tab. */
export function LoadBoundary({
  loading,
  hasData,
  message,
  apiError,
  reload,
  what,
  children,
}: {
  loading: boolean;
  hasData: boolean;
  message: string | null;
  apiError: ApiError | null;
  reload: () => void;
  what: string;
  children: ReactNode;
}) {
  if (loading && !hasData) return <Loading label={`Loading ${what.toLowerCase()}…`} />;
  if (apiError?.code === 'results_not_released') return <NotReleased what={what} error={apiError} />;
  if (apiError?.code === 'result_pending_review' || apiError?.code === 'grading_incomplete') {
    return <PendingReviewNotice message={apiError.message} />;
  }
  if (!hasData) return <ErrorNotice message={message ?? `Could not load ${what.toLowerCase()}.`} onRetry={reload} />;
  return <>{children}</>;
}

export function PendingReviewNotice({ message }: { message?: string }) {
  return (
    <div className="notice notice-info" role="status">
      <p className="font-medium">Your result is being reviewed.</p>
      <p className="mt-1">
        {message ?? 'It will appear here once the examiners have finished checking it.'} No score is shown until then, so nothing here can mislead you.
      </p>
    </div>
  );
}
