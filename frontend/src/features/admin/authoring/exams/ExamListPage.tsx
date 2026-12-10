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

const STATUS_TAG: Record<Exam['status'], string> = { draft: 'tag-warning', published: 'tag-forest', closed: '' };

export default function ExamListPage() {
  const navigate = useNavigate();
  const { data, error, loading, reload } = useResource(() => examApi.list(), []);
  const [creating, setCreating] = useState(false);
  const [toDelete, setToDelete] = useState<Exam | null>(null);
  const [busy, setBusy] = useState(false);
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
                <th scope="col">Timing</th>
                <th scope="col" className="num">Questions</th>
                <th scope="col" className="num">In progress</th>
                <th scope="col" className="num">Submitted</th>
                <th scope="col">Updated</th>
                <th scope="col"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {data?.map((e) => (
                <tr key={e.id}>
                  <td className="min-w-[180px] font-medium"><Link to={`/admin/exams/${e.id}/build`}>{e.title}</Link></td>
                  <td><span className={`tag ${STATUS_TAG[e.status]}`}>{e.status}</span></td>
                  <td className="min-w-[200px] text-soft">{scheduleBrief(e)}</td>
                  <td className="num">{e.counts.questions ?? 0}</td>
                  <td className="num">{e.counts.in_progress ?? 0}</td>
                  <td className="num">{e.counts.submitted ?? 0}</td>
                  <td className="whitespace-nowrap text-soft">{formatDateTime(e.updated_at)}</td>
                  <td>
                    <div className="flex justify-end gap-1">
                      <Link className="btn btn-sm no-underline" to={`/admin/exams/${e.id}/build`} aria-label={`Open ${e.title}`}>Open</Link>
                      <button type="button" className="btn btn-sm" onClick={() => void duplicate(e)} aria-label={`Duplicate ${e.title}`}>Duplicate</button>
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
      <NewExamDialog open={creating} onClose={() => setCreating(false)} onCreated={(e) => navigate(`/admin/exams/${e.id}/build`)} />
      <ConfirmDialog open={toDelete != null} title="Delete this draft?" confirmLabel="Delete draft" danger busy={busy} onClose={() => setToDelete(null)} onConfirm={() => void remove()}>
        <p><strong>{toDelete?.title}</strong> and its section structure will be deleted. Its questions stay in the question bank. This cannot be undone.</p>
      </ConfirmDialog>
    </AdminPage>
  );
}
