/** /admin — all examinations with their state, schedule and attempt counts. */
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { ConfirmDialog } from '../builder/Dialogs';
import { AdminPage } from '@/app/layouts';
import { EmptyState, ErrorNotice, Loading, PageHeader } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { formatDateTime } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { examApi } from '../client';
import { scheduleBrief } from '../timing';
import type { Exam } from '../types';
import { NewExamDialog } from './NewExamDialog';
import { SaveTemplateDialog } from './SaveTemplateDialog';

/** Columns hidden on phones so title, status and actions fit without sideways scrolling. */
const SECONDARY = 'hidden md:table-cell';

const STATUS_TAG: Record<Exam['status'], string> = { draft: 'tag-warning', published: 'tag-forest', closed: '' };

export default function ExamListPage() {
  const navigate = useNavigate();
  const { data, error, loading, reload } = useResource(() => examApi.list(), []);
  const [creating, setCreating] = useState(false);
  const [toDelete, setToDelete] = useState<Exam | null>(null);
  const [busy, setBusy] = useState(false);
  const [toTemplate, setToTemplate] = useState<Exam | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const duplicate = async (e: Exam) => {
    setActionError(null);
    try {
      const copy = await examApi.duplicate(e.id);
      navigate(`/admin/exams/${copy.id}/build`);
    } catch (err) {
      setActionError(errorMessage(err));
    }
  };
  const remove = async () => {
    if (!toDelete) return;
    setBusy(true);
    try {
      await examApi.remove(toDelete.id);
      setToDelete(null);
      await reload();
    } catch (err) {
      setActionError(errorMessage(err));
      setToDelete(null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <AdminPage wide>
      <PageHeader
        title="Examinations"
        description="Draft, published and closed examinations."
        actions={<button type="button" className="btn btn-primary" onClick={() => setCreating(true)}>New examination</button>}
      />
      {actionError && <div className="mb-3"><ErrorNotice message={actionError} /></div>}
      {info && <p className="notice notice-success mb-3" role="status">{info}</p>}
      {loading && !data ? <Loading /> : error ? <ErrorNotice message={error} onRetry={reload} /> : data && data.length === 0 ? (
        <EmptyState
          title="No examinations yet"
          action={<button type="button" className="btn btn-primary" onClick={() => setCreating(true)}>Create the first examination</button>}
        >
          Start from a template such as JEE, GATE or CAT style, then add questions in the paper builder.
        </EmptyState>
      ) : (
        <div className="table-wrap relative">
          <table className="table">
            <caption className="sr-only">Examinations</caption>
            <thead>
              <tr>
                <th scope="col">Title</th>
                <th scope="col">Status</th>
                <th scope="col" className={SECONDARY}>Timing</th>
                <th scope="col" className={`num ${SECONDARY}`}>Questions</th>
                <th scope="col" className={`num ${SECONDARY}`}>In progress</th>
                <th scope="col" className={`num ${SECONDARY}`}>Submitted</th>
                <th scope="col" className={SECONDARY}>Updated</th>
                <th scope="col"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {data?.map((e) => (
                <tr key={e.id}>
                  <td className="font-medium md:min-w-[180px]"><Link to={`/admin/exams/${e.id}/build`}>{e.title}</Link></td>
                  <td><span className={`tag ${STATUS_TAG[e.status]}`}>{e.status}</span></td>
                  <td className={`min-w-[200px] text-soft ${SECONDARY}`}>{scheduleBrief(e)}</td>
                  <td className={`num ${SECONDARY}`}>{e.counts.questions ?? 0}</td>
                  <td className={`num ${SECONDARY}`}>{e.counts.in_progress ?? 0}</td>
                  <td className={`num ${SECONDARY}`}>{e.counts.submitted ?? 0}</td>
                  <td className={`whitespace-nowrap text-soft ${SECONDARY}`}>{formatDateTime(e.updated_at)}</td>
                  <td>
                    {/* Stacked on phones so every action stays visible without sideways scrolling. */}
                    <div className="flex flex-col items-stretch gap-1 md:flex-row md:justify-end">
                      <Link className="btn btn-sm no-underline" to={`/admin/exams/${e.id}/build`} aria-label={`Open ${e.title}`}>Open</Link>
                      <button type="button" className="btn btn-sm" onClick={() => void duplicate(e)} aria-label={`Duplicate ${e.title}`}>Duplicate</button>
                      <button type="button" className="btn btn-sm" onClick={() => setToTemplate(e)} aria-label={`Save ${e.title} as a template`}>Template</button>
                      {e.status === 'draft' && !e.counts.attempts && (
                        <button type="button" className="btn btn-sm btn-danger" onClick={() => setToDelete(e)} aria-label={`Delete ${e.title}`}>Delete</button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <SaveTemplateDialog
        open={toTemplate != null}
        examId={toTemplate?.id ?? ''}
        defaultName={toTemplate?.title ?? ''}
        onClose={() => setToTemplate(null)}
        onSaved={(n) => setInfo(`Template “${n}” saved. Choose it when creating a new examination.`)}
      />
      <NewExamDialog open={creating} onClose={() => setCreating(false)} onCreated={(e) => navigate(`/admin/exams/${e.id}/build`)} />
      <ConfirmDialog open={toDelete != null} title="Delete this draft?" confirmLabel="Delete draft" danger busy={busy} onClose={() => setToDelete(null)} onConfirm={() => void remove()}>
        <p><strong>{toDelete?.title}</strong> and its section structure will be deleted. Its questions stay in the question bank. This cannot be undone.</p>
      </ConfirmDialog>
    </AdminPage>
  );
}
