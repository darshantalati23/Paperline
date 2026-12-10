/** /admin/imports/:jobId — validation report, decisions and commit. */
import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { AdminPage } from '@/app/layouts';
import { ErrorNotice, Loading, PageHeader } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { formatDateTime } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { importApi } from '../client';
import { formatBytes } from '../shared/bits';
import { ConfirmDialog } from '../shared/ConfirmDialog';
import { CommitWorkspace } from './CommitWorkspace';
import { STATUS_TAG } from './JobsTable';
import { ReportView } from './ReportView';

export function ImportJobPage() {
  const { jobId = '' } = useParams();
  const navigate = useNavigate();
  const { data: job, error, loading, reload } = useResource(() => importApi.job(jobId), [jobId]);
  const [discarding, setDiscarding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [discardError, setDiscardError] = useState<string | null>(null);
  const back = <Link to="/admin/imports">Imports</Link>;

  if (loading && !job) return <AdminPage wide><PageHeader title="Import" back={back} /><Loading /></AdminPage>;
  if (error || !job) return <AdminPage wide><PageHeader title="Import" back={back} /><ErrorNotice message={error ?? 'Import not found.'} onRetry={() => void reload()} /></AdminPage>;

  const discard = async () => {
    setBusy(true);
    try {
      await importApi.discard(job.id);
      navigate('/admin/imports');
    } catch (err) {
      setDiscardError(errorMessage(err));
      setBusy(false);
    }
  };
  const s = job.summary;
  const canDiscard = job.status === 'valid' || job.status === 'invalid';

  return (
    <AdminPage wide>
      <PageHeader
        back={back}
        title={job.original_filename}
        description={<>Uploaded {formatDateTime(job.created_at)} by {job.created_by} · {formatBytes(job.size_bytes)} · format {job.format_version}</>}
        actions={canDiscard ? <button type="button" className="btn btn-danger" onClick={() => setDiscarding(true)}>Discard upload</button> : undefined}
      />
      <div className="ops-job-summary">
        <span className={`tag ${STATUS_TAG[job.status].cls}`}>{STATUS_TAG[job.status].label}</span>
        <span>{s.sections ?? 0} sections</span>
        <span>{s.subsections ?? 0} subsections</span>
        <span>{s.groups ?? 0} passage groups</span>
        <span>{s.questions ?? 0} questions</span>
        <span>{s.assets ?? 0} images</span>
        {Object.entries(s.by_type ?? {}).map(([t, n]) => <span key={t} className="text-mute">{t}: {n}</span>)}
      </div>

      {job.status === 'discarded' && <div className="notice notice-info mt-3">This upload was discarded; its staged files were deleted.</div>}
      {(job.status as string) === 'expired' && <div className="notice notice-info mt-3">This upload was never committed and expired; its staged files were deleted. Upload the archive again to import it.</div>}
      {job.format_version && job.format_version !== '1.1' && job.status !== 'invalid' && <div className="notice notice-info mt-3">This archive uses format {job.format_version}. It is converted to format 1.1 while reading; the file itself is not changed.</div>}
      {job.status === 'committed' && (
        <div className="notice notice-success mt-3">
          Committed {formatDateTime(job.committed_at)}.{' '}
          {job.committed_exam_id && <Link to={`/admin/exams/${job.committed_exam_id}/build`}>Open the examination in the builder</Link>}
        </div>
      )}

      <div className="mt-4 ops-stack">
        {job.report && <ReportView errors={job.report.errors} warnings={job.report.warnings} invalid={job.status === 'invalid'} />}
        {job.status === 'valid' && job.tree && <CommitWorkspace job={job} />}
      </div>

      <ConfirmDialog
        open={discarding} title="Discard this upload?" confirmLabel="Discard upload" danger busy={busy} error={discardError}
        onCancel={() => { setDiscarding(false); setDiscardError(null); }} onConfirm={() => void discard()}
      >
        The staged files are deleted and the job disappears from the list. Nothing was imported, so no examination or question is affected.
      </ConfirmDialog>
    </AdminPage>
  );
}
