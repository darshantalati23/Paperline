/** /admin/questions — searchable, filterable question bank. */
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { AdminPage } from '@/app/layouts';
import { Checkbox, EmptyState, ErrorNotice, Loading, PageHeader, SelectField, TextField } from '@/components/ui';
import { ApiError, errorMessage } from '@/lib/api';
import { formatDate } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { QUESTION_TYPE_LABELS } from '@/lib/types';
import { ConfirmDialog, QUESTION_TYPES } from '../builder/Dialogs';
import { useCatalogue } from '../catalogue';
import { questionApi } from '../client';
import { DIFFICULTIES, type QuestionBrief } from '../types';

const PAGE = 25;

export default function QuestionBankPage() {
  const navigate = useNavigate();
  const [q, setQ] = useState('');
  const [type, setType] = useState('');
  const [difficulty, setDifficulty] = useState('');
  const [topic, setTopic] = useState('');
  const [preset, setPreset] = useState('');
  const [archived, setArchived] = useState(false);
  const [page, setPage] = useState(0);
  const [toDelete, setToDelete] = useState<QuestionBrief | null>(null);
  const [message, setMessage] = useState<{ kind: 'danger' | 'info'; text: string } | null>(null);

  const { catalogue } = useCatalogue();
  const topics = useResource(() => questionApi.topics(), []);
  const list = useResource(
    (signal) => new Promise<Awaited<ReturnType<typeof questionApi.list>>>((resolve, reject) => {
      // Light debounce so typing in the search box does not fire a request per key.
      const t = window.setTimeout(() => questionApi.list({ q, type, difficulty, topic, preset, archived, limit: PAGE, offset: page * PAGE }, signal).then(resolve, reject), 250);
      signal.addEventListener('abort', () => window.clearTimeout(t));
    }),
    [q, type, difficulty, topic, preset, archived, page],
  );

  const filterChange = <T,>(set: (v: T) => void) => (v: T) => { set(v); setPage(0); };
  const rows = list.data?.results ?? [];
  const count = list.data?.count ?? 0;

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

  return (
    <AdminPage wide>
      <PageHeader
        title="Question bank"
        description="Every question across your examinations. Edits here also change the papers that use the question."
        actions={<Link className="btn btn-primary no-underline" to="/admin/questions/new">New question</Link>}
      />
      <form className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-[2fr_1fr_1fr_1fr_1.4fr_auto]" role="search" aria-label="Filter questions" onSubmit={(e) => e.preventDefault()}>
        <TextField label="Search" type="search" value={q} placeholder="Title, text or external ID" onChange={(e) => filterChange(setQ)(e.target.value)} />
        <SelectField label="Type" value={type} onChange={(e) => filterChange(setType)(e.target.value)}>
          <option value="">All</option>
          {QUESTION_TYPES.map((t) => <option key={t} value={t}>{QUESTION_TYPE_LABELS[t]}</option>)}
        </SelectField>
        <SelectField label="Difficulty" value={difficulty} onChange={(e) => filterChange(setDifficulty)(e.target.value)}>
          <option value="">All</option>
          {DIFFICULTIES.filter((d) => d.value).map((d) => <option key={d.value} value={d.value}>{d.label}</option>)}
        </SelectField>
        <SelectField label="Topic" value={topic} onChange={(e) => filterChange(setTopic)(e.target.value)}>
          <option value="">All</option>
          {topics.data?.map((t) => <option key={t} value={t}>{t}</option>)}
        </SelectField>
        <SelectField label="Grading preset" value={preset} onChange={(e) => filterChange(setPreset)(e.target.value)}>
          <option value="">All</option>
          {catalogue?.presets.map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}
        </SelectField>
        <div className="flex items-end pb-1.5"><Checkbox label="Show archived" checked={archived} onChange={filterChange(setArchived)} /></div>
      </form>

      {message && <div className="mb-3"><div className={`notice notice-${message.kind}`} role="status">{message.text}</div></div>}
      {list.loading && !list.data ? <Loading /> : list.error ? <ErrorNotice message={list.error} onRetry={list.reload} /> : rows.length === 0 ? (
        <EmptyState title={q || type || difficulty || topic || preset ? 'No questions match these filters' : 'The question bank is empty'} action={<Link className="btn btn-primary no-underline" to="/admin/questions/new">Create a question</Link>}>
          Questions you create in a paper or here are collected in this bank.
        </EmptyState>
      ) : (
        <>
          <div className="table-wrap relative">
            <table className="table">
              <caption className="sr-only">Questions</caption>
              <thead>
                <tr><th scope="col">Question</th><th scope="col">Type</th><th scope="col">Difficulty</th><th scope="col">Topics</th><th scope="col">Preset</th><th scope="col">Problems</th><th scope="col">Updated</th><th scope="col"><span className="sr-only">Actions</span></th></tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className={r.is_archived ? 'opacity-60' : ''}>
                    <td className="min-w-[220px] max-w-[360px]">
                      <Link to={`/admin/questions/${r.id}`} className="font-medium">{r.title || (r.snippet ?? '').replace(/\s+/g, ' ').slice(0, 90) || 'Untitled question'}</Link>
                      {r.external_id && <span className="ml-2 text-xs text-mute">{r.external_id}</span>}
                      {r.is_archived && <span className="tag ml-2">archived</span>}
                    </td>
                    <td className="whitespace-nowrap">{QUESTION_TYPE_LABELS[r.type].replace(/ \(.*\)/, '')}</td>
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
              <button type="button" className="btn btn-sm" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>Previous</button>
              <button type="button" className="btn btn-sm" disabled={(page + 1) * PAGE >= count} onClick={() => setPage((p) => p + 1)}>Next</button>
            </span>
          </div>
        </>
      )}
      <ConfirmDialog open={toDelete != null} title="Delete this question?" confirmLabel="Delete question" danger onClose={() => setToDelete(null)} onConfirm={() => void doDelete()}>
        <p>&ldquo;{toDelete?.title || 'Untitled question'}&rdquo; will be permanently deleted. Questions that are part of an examination cannot be deleted; archive those instead.</p>
      </ConfirmDialog>
    </AdminPage>
  );
}
