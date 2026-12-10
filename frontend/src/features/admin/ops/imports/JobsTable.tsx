import { Link } from 'react-router';
import { EmptyState, ErrorNotice, Loading } from '@/components/ui';
import { formatDateTime } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { importApi } from '../client';
import { formatBytes } from '../shared/bits';
import type { JobStatus } from '../types';

export const STATUS_TAG: Record<JobStatus | 'expired', { label: string; cls: string }> = {
  valid: { label: 'Valid', cls: 'tag-success' },
  invalid: { label: 'Invalid', cls: 'tag-danger' },
  committed: { label: 'Committed', cls: 'tag-forest' },
  discarded: { label: 'Discarded', cls: '' },
  expired: { label: 'Expired', cls: '' },
};

export function JobsTable() {
  const { data, error, loading, reload } = useResource(() => importApi.jobs(), []);
  return (
    <section aria-labelledby="jobs-title" className="ops-block">
      <h2 id="jobs-title" className="text-lg">Recent uploads</h2>
      {loading && !data ? (
        <Loading />
      ) : error ? (
        <ErrorNotice message={error} onRetry={() => void reload()} />
      ) : !data || data.length === 0 ? (
        <EmptyState title="Nothing uploaded yet">Download the sample archive below to see what a valid file looks like.</EmptyState>
      ) : (
        <div className="table-wrap mt-2">
          <table className="table">
            <caption className="sr-only">Recent import jobs</caption>
            <thead>
              <tr>
                <th scope="col">File</th>
                <th scope="col">Status</th>
                <th scope="col" className="num">Sections</th>
                <th scope="col" className="num">Questions</th>
                <th scope="col" className="num">Errors</th>
                <th scope="col" className="num">Warnings</th>
                <th scope="col">Uploaded</th>
                <th scope="col"><span className="sr-only">Open</span></th>
              </tr>
            </thead>
            <tbody>
              {data.map((j) => (
                <tr key={j.id}>
                  <td>
                    <Link to={`/admin/imports/${j.id}`} className="font-medium">{j.original_filename}</Link>
                    <div className="text-xs text-mute">{formatBytes(j.size_bytes)}</div>
                  </td>
                  <td><span className={`tag ${STATUS_TAG[j.status].cls}`}>{STATUS_TAG[j.status].label}</span></td>
                  <td className="num">{j.summary.sections ?? 0}</td>
                  <td className="num">{j.summary.questions ?? 0}</td>
                  <td className="num">{j.error_count}</td>
                  <td className="num">{j.warning_count}</td>
                  <td>{formatDateTime(j.created_at)}<div className="text-xs text-mute">{j.created_by}</div></td>
                  <td><Link to={`/admin/imports/${j.id}`} className="btn btn-sm">{j.status === 'valid' ? 'Review' : 'View'}</Link></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
