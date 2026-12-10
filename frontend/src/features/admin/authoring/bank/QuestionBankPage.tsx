/** /admin/questions — searchable, filterable question bank with verification states and bulk actions. */
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { AdminPage } from '@/app/layouts';
import { EmptyState, ErrorNotice, Loading, PageHeader } from '@/components/ui';
import { ApiError, errorMessage } from '@/lib/api';
import { formatDate } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { QUESTION_TYPE_LABELS } from '@/lib/types';
import { ConfirmDialog } from '../builder/Dialogs';
import { useCatalogue } from '../catalogue';
import { questionApi } from '../client';
import { BankFilterBar } from './BankFilterBar';
import { EMPTY_FILTERS, SOURCE_LABELS, bankApi, hasAnyFilter, type BankFilters, type BankRow } from './bankApi';
import { BulkBar } from './BulkBar';
import { VerificationBadge } from './VerificationBadge';
import { VerifyDialog } from './VerifyDialog';

const PAGE = 25;

export default function QuestionBankPage() {
  const navigate = useNavigate();
  const [filters, setFilters] = useState<BankFilters>(EMPTY_FILTERS);
  const [page, setPage] = useState(0);
  const [toDelete, setToDelete] = useState<BankRow | null>(null);
  const [toVerify, setToVerify] = useState<BankRow | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [message, setMessage] = useState<{ kind: 'danger' | 'info'; text: string } | null>(null);

  const { catalogue } = useCatalogue();
  const topics = useResource(() => questionApi.topics(), []);
  const list = useResource(
    (signal) => new Promise<Awaited<ReturnType<typeof bankApi.list>>>((resolve, reject) => {
      // Light debounce so typing in the search box does not fire a request per key.
      const t = window.setTimeout(() => bankApi.list(filters, PAGE, page * PAGE, signal).then(resolve, reject), 250);
      signal.addEventListener('abort', () => window.clearTimeout(t));
    }),
    [JSON.stringify(filters), page],
  );

  const change = (patch: Partial<BankFilters>) => { setFilters((f) => ({ ...f, ...patch })); setPage(0); setSelected(new Set()); };
  const rows = list.data?.results ?? [];
  const count = list.data?.count ?? 0;

  const selectAll = useRef<HTMLInputElement>(null);
  const allOnPage = rows.length > 0 && rows.every((r) => selected.has(r.id));
  const someOnPage = rows.some((r) => selected.has(r.id));
  useEffect(() => { if (selectAll.current) selectAll.current.indeterminate = someOnPage && !allOnPage; }, [someOnPage, allOnPage]);

  const toggle = (id: string, on: boolean) => setSelected((s) => { const n = new Set(s); if (on) n.add(id); else n.delete(id); return n; });
  const togglePage = (on: boolean) => setSelected((s) => { const n = new Set(s); for (const r of rows) { if (on) n.add(r.id); else n.delete(r.id); } return n; });

  const act = async (fn: () => Promise<unknown>) => {
    setMessage(null);
    try {
      await fn();
      await list.reload();
    } catch (err) {
      setMessage({ kind: 'danger', text: errorMessage(err) });
    }
  };
  const doDelete = async () => {
    if (!toDelete) return;
    const target = toDelete;
    setToDelete(null);
    try {
      await questionApi.remove(target.id);
      await list.reload();
    } catch (err) {
      if (err instanceof ApiError && err.code === 'question_in_use') {
        setMessage({ kind: 'info', text: `"${target.title || 'This question'}" is part of an examination draft, so it cannot be deleted. Remove it from those papers first, or archive it to hide it from the bank.` });
      } else setMessage({ kind: 'danger', text: errorMessage(err) });
    }
  };

  const label = (r: BankRow) => r.title || (r.snippet ?? '').replace(/\s+/g, ' ').slice(0, 90) || 'Untitled question';

  return (
    <AdminPage wide>
      <PageHeader
        title="Question bank"
        description="Every question across your examinations. Edits here also change the papers that use the question."
        actions={<Link className="btn btn-primary no-underline" to="/admin/questions/new">New question</Link>}
      />
      <BankFilterBar
        filters={filters}
        topics={topics.data ?? []}
        catalogue={catalogue}
        onChange={change}
        onReset={() => { setFilters(EMPTY_FILTERS); setPage(0); setSelected(new Set()); }}
      />

      {message && <div className="mb-3"><div className={`notice notice-${message.kind}`} role="status">{message.text}</div></div>}
      {list.loading && !list.data ? <Loading /> : list.error ? <ErrorNotice message={list.error} onRetry={list.reload} /> : rows.length === 0 ? (
        <EmptyState title={hasAnyFilter(filters) ? 'No questions match these filters' : 'The question bank is empty'} action={<Link className="btn btn-primary no-underline" to="/admin/questions/new">Create a question</Link>}>
          Questions you create in a paper or here are collected in this bank.
        </EmptyState>
      ) : (
        <>
          <div className="table-wrap relative">
            <table className="table">
              <caption className="sr-only">Questions. Tick rows to change several questions at once.</caption>
              <thead>
                <tr>
                  <th scope="col" className="w-8"><input ref={selectAll} type="checkbox" aria-label="Select all questions on this page" checked={allOnPage} onChange={(e) => togglePage(e.target.checked)} /></th>
                  <th scope="col">Question</th><th scope="col">Type</th><th scope="col">Status</th><th scope="col">Difficulty</th><th scope="col">Topics</th><th scope="col">Preset</th><th scope="col">Problems</th><th scope="col">Updated</th><th scope="col"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className={`${r.is_archived ? 'opacity-60' : ''} ${selected.has(r.id) ? 'bg-forest-tint' : ''}`}>
                    <td><input type="checkbox" aria-label={`Select ${label(r)}`} checked={selected.has(r.id)} onChange={(e) => toggle(r.id, e.target.checked)} /></td>
                    <td className="min-w-[220px] max-w-[360px]">
                      <Link to={`/admin/questions/${r.id}`} className="font-medium">{label(r)}</Link>
                      {r.external_id && <span className="ml-2 text-xs text-mute">{r.external_id}</span>}
                      {r.is_archived && <span className="tag ml-2">archived</span>}
                      <div className="mt-1 flex flex-wrap gap-1 text-xs">
                        {r.has_duplicates && <span className="tag tag-warning" title="Another question has the same text and options">Possible duplicate</span>}
                        {r.has_image && <span className="tag">Image</span>}
                        {!r.has_solution && <span className="tag">No solution</span>}
                        {r.source !== 'manual' && <span className="text-mute">{SOURCE_LABELS[r.source]}</span>}
                      </div>
                    </td>
                    <td className="whitespace-nowrap">{QUESTION_TYPE_LABELS[r.type].replace(/ \(.*\)/, '')}</td>
                    <td className="whitespace-nowrap">
                      <button type="button" className="cursor-pointer border-0 bg-transparent p-0" aria-label={`Verification: ${r.verification_status.replace('_', ' ')}. Change status`} onClick={() => setToVerify(r)}>
                        <VerificationBadge status={r.verification_status} />
                      </button>
                    </td>
                    <td>{r.difficulty || <span className="text-mute">—</span>}</td>
                    <td className="max-w-[180px] text-soft">{r.topics.join(', ') || '—'}</td>
                    <td className="whitespace-nowrap text-soft">{r.preset?.name ?? <span className="text-danger">none</span>}</td>
                    <td>{r.error_count ? <span className="tag tag-danger">{r.error_count}</span> : <span className="text-mute">—</span>}</td>
                    <td className="whitespace-nowrap text-soft">{formatDate(r.updated_at)}</td>
                    <td>
                      <div className="flex justify-end gap-1">
                        <Link className="btn btn-sm no-underline" to={`/admin/questions/${r.id}`}>Edit</Link>
                        <button type="button" className="btn btn-sm" onClick={() => void act(async () => { const c = await questionApi.duplicate(r.id); navigate(`/admin/questions/${c.id}`); })}>Duplicate</button>
                        <button type="button" className="btn btn-sm" onClick={() => void act(() => questionApi.patch(r.id, { is_archived: !r.is_archived }))}>{r.is_archived ? 'Restore' : 'Archive'}</button>
                        <button type="button" className="btn btn-sm btn-danger" onClick={() => setToDelete(r)}>Delete</button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-3 flex items-center justify-between text-sm text-soft">
            <span>{page * PAGE + 1}–{page * PAGE + rows.length} of {count}</span>
            <span className="flex gap-2">
              <button type="button" className="btn btn-sm" disabled={page === 0} onClick={() => { setPage((p) => p - 1); setSelected(new Set()); }}>Previous</button>
              <button type="button" className="btn btn-sm" disabled={(page + 1) * PAGE >= count} onClick={() => { setPage((p) => p + 1); setSelected(new Set()); }}>Next</button>
            </span>
          </div>
        </>
      )}
      {selected.size > 0 && (
        <BulkBar
          selected={[...selected]}
          catalogue={catalogue}
          topics={topics.data ?? []}
          onClear={() => setSelected(new Set())}
          onDone={() => { void list.reload(); void topics.reload(); }}
        />
      )}
      <VerifyDialog
        question={toVerify ? { id: toVerify.id, title: label(toVerify), status: toVerify.verification_status, note: toVerify.verification?.note ?? '' } : null}
        onClose={() => setToVerify(null)}
        onDone={() => { setToVerify(null); void list.reload(); }}
      />
      <ConfirmDialog open={toDelete != null} title="Delete this question?" confirmLabel="Delete question" danger onClose={() => setToDelete(null)} onConfirm={() => void doDelete()}>
        <p>&ldquo;{toDelete?.title || 'Untitled question'}&rdquo; will be permanently deleted. Questions that are part of an examination cannot be deleted; archive those instead.</p>
      </ConfirmDialog>
    </AdminPage>
  );
}
