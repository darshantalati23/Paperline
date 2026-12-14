import { useAuth } from '@/features/auth/AuthContext';
import { formatDateTime } from '@/lib/format';
import { Wordmark } from './ui';

/** Letterhead that appears only on paper: what the report is, whose it is and when it was printed. */
export function PrintHeader({ report }: { report: string }) {
  const { user } = useAuth();
  return (
    <div className="print-head">
      <Wordmark />
      <div>
        <strong>{report}</strong>
        {user && <span>{user.display_name} · {user.email}</span>}
        <span>Printed {formatDateTime(new Date().toISOString())}</span>
      </div>
    </div>
  );
}
