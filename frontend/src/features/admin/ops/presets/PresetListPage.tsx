/** /admin/presets — catalogue of grading presets. */
import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { AdminPage } from '@/app/layouts';
import { EmptyState, ErrorNotice, Loading, PageHeader } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { QUESTION_TYPE_LABELS, type QuestionType } from '@/lib/types';
import { useResource } from '@/lib/useResource';
import { gradingApi } from '../client';
import type { Preset } from '../types';

export function PresetListPage() {
  const navigate = useNavigate();
  const strategies = useResource(() => gradingApi.strategies(), []);
  const presets = useResource(() => gradingApi.presets(), []);
  const [type, setType] = useState<QuestionType | ''>('');
  const [query, setQuery] = useState('');
  const [showArchived, setShowArchived] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const strategyInfo = (key: string) => strategies.data?.find((s) => s.key === key);
  const latest = (p: Preset) => p.versions.find((v) => v.version === p.latest_version) ?? p.versions[p.versions.length - 1];

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (presets.data ?? []).filter((p) => {
      if (p.archived && !showArchived) return false;
      const v = latest(p);
      if (type && !(v && strategyInfo(v.strategy)?.types.includes(type))) return false;
      if (q && !`${p.key} ${p.name} ${v?.summary ?? ''}`.toLowerCase().includes(q)) return false;
      return true;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [presets.data, strategies.data, type, query, showArchived]);

  const toggleArchive = async (p: Preset) => {
    setActionError(null);
    try {
      await gradingApi.patch(p.key, { archived: !p.archived });
      await presets.reload();
    } catch (err) {
      setActionError(errorMessage(err));
    }
  };

  const types = Object.keys(QUESTION_TYPE_LABELS) as QuestionType[];
  const error = presets.error ?? strategies.error;

  return (
    <AdminPage wide>
      <PageHeader
        title="Grading presets"
        description="Named marking policies. Each change creates an immutable version, so published examinations never change."
        actions={<Link to="/admin/presets/new" className="btn btn-primary">New preset</Link>}
      />
      <div className="ops-toolbar" role="search">
        <div className="field">
          <label className="field-label" htmlFor="preset-q">Search</label>
          <input id="preset-q" className="input" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Name, key or summary" />
        </div>
        <div className="field">
          <label className="field-label" htmlFor="preset-type">Question type</label>
          <select id="preset-type" className="select" value={type} onChange={(e) => setType(e.target.value as QuestionType | '')}>
            <option value="">All types</option>
            {types.map((t) => <option key={t} value={t}>{QUESTION_TYPE_LABELS[t]}</option>)}
          </select>
        </div>
        <label className="ops-inline-check">
          <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} /> Show archived
        </label>
      </div>
      {actionError && <div className="mb-3"><ErrorNotice message={actionError} /></div>}
      {presets.loading && !presets.data ? (
        <Loading />
      ) : error ? (
        <ErrorNotice message={error} onRetry={() => void presets.reload()} />
      ) : rows.length === 0 ? (
        <EmptyState title="No presets match">Change the filters, or create a new preset.</EmptyState>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <caption className="sr-only">Grading presets</caption>
            <thead>
              <tr>
                <th scope="col">Preset</th>
                <th scope="col">Strategy</th>
                <th scope="col">Student-facing summary</th>
                <th scope="col">Kind</th>
                <th scope="col" className="num">Version</th>
                <th scope="col" className="num">Questions</th>
                <th scope="col"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => {
                const v = latest(p);
                return (
                  <tr key={p.key} className={p.archived ? 'ops-archived' : ''}>
                    <td>
                      <Link to={`/admin/presets/${p.key}`} className="font-medium">{p.name}</Link>
                      <div className="mono text-xs text-mute">{p.key}</div>
                    </td>
                    <td>
                      {v ? strategyInfo(v.strategy)?.label ?? v.strategy : '—'}
                      <div className="text-xs text-mute">
                        {(v && strategyInfo(v.strategy)?.types.map((t) => QUESTION_TYPE_LABELS[t].replace(/ \(.*\)/, '')).join(', ')) ?? ''}
                      </div>
                    </td>
                    <td className="text-soft">{v?.summary || '—'}</td>
                    <td>
                      <span className="tag">{p.is_builtin ? 'Built-in' : 'Custom'}</span>
                      {p.archived && <span className="tag tag-warning ml-1">Archived</span>}
                    </td>
                    <td className="num">v{p.latest_version}</td>
                    <td className="num">{p.usage_count}</td>
                    <td>
                      <div className="flex flex-wrap gap-1 justify-end">
                        <Link to={`/admin/presets/${p.key}`} className="btn btn-sm">Open</Link>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => navigate(`/admin/presets/new?from=${encodeURIComponent(v?.ref ?? p.key)}`)}
                        >
                          New from this preset
                        </button>
                        <button type="button" className="btn btn-sm btn-quiet" onClick={() => void toggleArchive(p)} aria-label={`${p.archived ? 'Restore' : 'Archive'} ${p.name}`}>
                          {p.archived ? 'Restore' : 'Archive'}
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </AdminPage>
  );
}
