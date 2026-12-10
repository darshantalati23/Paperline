import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { Markdown } from '@/components/Markdown';
import { EmptyState, ErrorNotice, Loading, PageHeader } from '@/components/ui';
import { ApiError, errorMessage } from '@/lib/api';
import { formatDate, formatDuration, formatScore, pluralize } from '@/lib/format';
import { useLoad } from '@/features/student/hooks';
import { learningApi, REASON_LABEL, CLASS_LABEL, type NotebookEntry, type EntryReason } from './api';
import { LearnNav, Passage, entryResponse } from './common';
import './learning.css';

interface Filters { status: string; reason: string; topic: string; exam: string; tag: string }
const NO_FILTERS: Filters = { status: 'open', reason: '', topic: '', exam: '', tag: '' };

function matches(e: NotebookEntry, f: Filters): boolean {
  if (f.status && e.status !== f.status) return false;
  if (f.reason === 'bookmark') {
    if (!(e.bookmarked || e.reason === 'bookmark')) return false;
  } else if (f.reason && e.reason !== f.reason) return false;
  if (f.topic && !e.topics.includes(f.topic)) return false;
  if (f.exam && e.exam.id !== f.exam) return false;
  if (f.tag && !e.tags.includes(f.tag)) return false;
  return true;
}

function recurrenceText(n: number): string {
  return n > 1 ? `missed ${n} times across papers` : 'first time in your notebook';
}

function EntryDetail({ entry, onChanged, onRemoved }: { entry: NotebookEntry; onChanged: (e: NotebookEntry) => void; onRemoved: (id: number) => void }) {
  const [note, setNote] = useState(entry.note);
  const [tags, setTags] = useState(entry.tags.join(', '));
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);

  const patch = async (body: Parameters<typeof learningApi.update>[1], okText: string) => {
    setBusy(true);
    setMsg(null);
    try {
      const updated = await learningApi.update(entry.id, body);
      onChanged(updated);
      setMsg({ ok: true, text: okText });
    } catch (err) {
      setMsg({ ok: false, text: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const saveNotes = () =>
    patch({ note, tags: tags.split(',').map((t) => t.trim()).filter(Boolean) }, 'Note and tags saved.');

  const remove = async () => {
    setBusy(true);
    try {
      await learningApi.remove(entry.id);
      onRemoved(entry.id);
    } catch (err) {
      setMsg({ ok: false, text: errorMessage(err) });
      setBusy(false);
    }
  };

  return (
    <div className="lrn-detail">
      <Passage group={entry.group} />
      <div className="lrn-label">Question</div>
      <Markdown source={entry.content_md} className="lrn-exam" />

      <dl className="lrn-answers">
        <div>
          <dt>Your response</dt>
          <dd>
            {entryResponse(entry)}
            {entry.classification && (
              <span className="lrn-dim"> · {CLASS_LABEL[entry.classification] ?? entry.classification}
                {entry.score != null && ` (${formatScore(entry.score)} of ${formatScore(entry.max_score)})`}
              </span>
            )}
          </dd>
        </div>
        <div>
          <dt>Correct answer</dt>
          <dd>{entry.correct_answer || '—'}</dd>
        </div>
        <div>
          <dt>Viewing time</dt>
          <dd>
            {formatDuration(entry.time_spent_seconds)}
            <span className="lrn-dim"> on screen, not necessarily time spent solving</span>
          </dd>
        </div>
        <div>
          <dt>Recurrence</dt>
          <dd>{recurrenceText(entry.recurrence)}</dd>
        </div>
      </dl>

      {entry.solution_md && (
        <div className="lrn-solution">
          <div className="lrn-label">Solution</div>
          <Markdown source={entry.solution_md} className="lrn-exam" />
        </div>
      )}

      <div className="lrn-edit no-print">
        <div className="lrn-edit-grid">
          <div className="field">
            <label className="field-label" htmlFor={`note-${entry.id}`}>Personal note</label>
            <textarea id={`note-${entry.id}`} className="textarea" rows={3} maxLength={5000} value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
          <div className="field">
            <label className="field-label" htmlFor={`tags-${entry.id}`}>Tags</label>
            <input id={`tags-${entry.id}`} className="input" value={tags} onChange={(e) => setTags(e.target.value)} aria-describedby={`tags-hint-${entry.id}`} />
            <span id={`tags-hint-${entry.id}`} className="field-hint">Separate with commas.</span>
          </div>
        </div>
        <div className="lrn-actions">
          <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={saveNotes}>Save note and tags</button>
          {entry.status === 'open' ? (
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => patch({ status: 'mastered' }, 'Marked as mastered.')}>Mark mastered</button>
          ) : (
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => patch({ status: 'open' }, 'Reopened.')}>Reopen</button>
          )}
          {!confirmRemove ? (
            <button type="button" className="btn btn-sm btn-quiet btn-danger" disabled={busy} onClick={() => setConfirmRemove(true)}>Remove from notebook</button>
          ) : (
            <span className="lrn-confirm" role="group" aria-label="Confirm removal">
              Remove this entry?
              <button type="button" className="btn btn-sm btn-danger" disabled={busy} onClick={remove}>Yes, remove</button>
              <button type="button" className="btn btn-sm" onClick={() => setConfirmRemove(false)}>Keep</button>
            </span>
          )}
          <span role="status" aria-live="polite" className={msg && !msg.ok ? 'lrn-err' : 'lrn-dim'}>{msg?.text}</span>
        </div>
      </div>
      {entry.note && <p className="print-only lrn-note-print"><strong>Note:</strong> {entry.note}</p>}
    </div>
  );
}

export function NotebookPage() {
  const navigate = useNavigate();
  const nb = useLoad((s) => learningApi.notebook(s), []);
  const topics = useLoad((s) => learningApi.topics(s), []);
  const [overrides, setOverrides] = useState<Record<number, NotebookEntry>>({});
  const [removed, setRemoved] = useState<Set<number>>(new Set());
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [open, setOpen] = useState<Set<number>>(new Set());
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [syncing, setSyncing] = useState(false);
  const [syncMsg, setSyncMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const [printAll, setPrintAll] = useState(false);

  const all = useMemo(
    () => (nb.data?.results ?? []).filter((e) => !removed.has(e.id)).map((e) => overrides[e.id] ?? e),
    [nb.data, overrides, removed],
  );
  const visible = useMemo(() => all.filter((e) => matches(e, filters)), [all, filters]);
  const exams = useMemo(() => [...new Map(all.map((e) => [e.exam.id, e.exam.title])).entries()], [all]);
  const allTopics = useMemo(() => [...new Set(all.flatMap((e) => e.topics))].sort(), [all]);
  const allTags = useMemo(() => [...new Set(all.flatMap((e) => e.tags))].sort(), [all]);

  const set = (k: keyof Filters) => (ev: React.ChangeEvent<HTMLSelectElement>) => setFilters((f) => ({ ...f, [k]: ev.target.value }));
  const toggle = (setter: typeof setOpen, id: number) =>
    setter((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id); else n.add(id);
      return n;
    });

  const sync = async () => {
    setSyncing(true);
    setSyncMsg(null);
    try {
      const { added } = await learningApi.sync();
      setSyncMsg({ ok: true, text: added ? `Added ${pluralize(added, 'new entry', 'new entries')} to your notebook.` : 'Nothing new to collect. Your notebook is up to date.' });
      nb.reload();
      topics.reload();
    } catch (err) {
      setSyncMsg({ ok: false, text: errorMessage(err) });
    } finally {
      setSyncing(false);
    }
  };

  const start = async (body: Parameters<typeof learningApi.practiceCreate>[0]) => {
    setStartError(null);
    try {
      const session = await learningApi.practiceCreate(body);
      navigate(`/learning/practice/${session.id}`);
    } catch (err) {
      setStartError(err instanceof ApiError ? err.message : errorMessage(err));
    }
  };

  const print = () => {
    setPrintAll(true);
    window.setTimeout(() => {
      window.print();
      setPrintAll(false);
    }, 150);
  };

  const filtered = JSON.stringify(filters) !== JSON.stringify(NO_FILTERS);
  const selectedVisible = visible.filter((e) => selected.has(e.id));

  return (
    <div className="lrn-page">
      <PageHeader
        title="Mistake notebook"
        description="Questions you missed in released attempts, kept for revision."
        actions={
          <>
            <button type="button" className="btn btn-primary" onClick={sync} disabled={syncing}>
              {syncing ? 'Collecting…' : 'Collect new mistakes'}
            </button>
            <button type="button" className="btn" onClick={print} disabled={!visible.length}>Print</button>
          </>
        }
      />
      <LearnNav />
      <p className="print-only">Mistake notebook · printed {formatDate(new Date().toISOString())}</p>
      <div role="status" aria-live="polite" className="lrn-sync">
        {syncMsg && <div className={`notice ${syncMsg.ok ? 'notice-success' : 'notice-danger'}`}>{syncMsg.text}</div>}
      </div>
      {startError && <div className="notice notice-danger" role="alert">{startError}</div>}

      {nb.loading && !nb.data && <Loading label="Loading your notebook…" />}
      {nb.message && <ErrorNotice message={nb.message} onRetry={nb.reload} />}

      {nb.data && all.length === 0 && (
        <EmptyState
          title="Your notebook is empty"
          action={<button type="button" className="btn" onClick={sync} disabled={syncing}>Collect new mistakes</button>}
        >
          Entries appear once the answers for an examination you submitted have been released to you. Incorrect and partly correct
          questions, and questions left unanswered after a long look, are collected for you. See <Link to="/results">Results</Link> for released attempts.
        </EmptyState>
      )}

      {nb.data && all.length > 0 && (
        <div className="lrn-layout">
          <section aria-label="Notebook entries" className="lrn-main">
            <form className="lrn-filters no-print" onSubmit={(e) => e.preventDefault()} aria-label="Filter entries">
              <label>Status
                <select className="select" value={filters.status} onChange={set('status')}>
                  <option value="open">Still practising</option>
                  <option value="mastered">Mastered</option>
                  <option value="">All</option>
                </select>
              </label>
              <label>Reason
                <select className="select" value={filters.reason} onChange={set('reason')}>
                  <option value="">Any</option>
                  <option value="incorrect">Incorrect</option>
                  <option value="partial">Partially correct</option>
                  <option value="unanswered_high_time">Unanswered after a long look</option>
                  <option value="bookmark">Bookmarked</option>
                </select>
              </label>
              <label>Topic
                <select className="select" value={filters.topic} onChange={set('topic')}>
                  <option value="">Any</option>
                  {allTopics.map((t) => <option key={t} value={t}>{t}</option>)}
                </select>
              </label>
              <label>Examination
                <select className="select" value={filters.exam} onChange={set('exam')}>
                  <option value="">Any</option>
                  {exams.map(([id, title]) => <option key={id} value={id}>{title}</option>)}
                </select>
              </label>
              <label>Tag
                <select className="select" value={filters.tag} onChange={set('tag')}>
                  <option value="">Any</option>
                  {allTags.map((t) => <option key={t} value={t}>{t}</option>)}
                </select>
              </label>
              {filtered && <button type="button" className="btn btn-sm btn-quiet" onClick={() => setFilters(NO_FILTERS)}>Reset filters</button>}
            </form>

            <div className="lrn-toolbar no-print">
              <span className="lrn-dim" aria-live="polite">{pluralize(visible.length, 'entry', 'entries')}{selectedVisible.length ? ` · ${selectedVisible.length} selected` : ''}</span>
              <button type="button" className="btn btn-sm" disabled={!visible.length}
                onClick={() => setSelected(selectedVisible.length === visible.length ? new Set() : new Set(visible.map((e) => e.id)))}>
                {selectedVisible.length === visible.length && visible.length ? 'Clear selection' : 'Select all shown'}
              </button>
              <button type="button" className="btn btn-sm btn-primary" disabled={!selectedVisible.length}
                onClick={() => start({ entry_ids: selectedVisible.map((e) => e.id), count: 30 })}>
                Practise selected
              </button>
            </div>

            {visible.length === 0 ? (
              <p className="lrn-dim lrn-none">No entries match these filters.</p>
            ) : (
              <ul className="lrn-list">
                {visible.map((e) => {
                  const expanded = printAll || open.has(e.id);
                  return (
                    <li key={e.id} className="lrn-entry" data-status={e.status}>
                      <div className="lrn-entry-head">
                        <input type="checkbox" className="no-print" checked={selected.has(e.id)} onChange={() => toggle(setSelected, e.id)}
                          aria-label={`Select question ${e.number ?? ''} from ${e.exam.title}`} />
                        <button type="button" className="lrn-toggle" aria-expanded={expanded} aria-controls={`entry-${e.id}`}
                          onClick={() => toggle(setOpen, e.id)}>
                          <span className="lrn-chev" aria-hidden="true">{expanded ? '▾' : '▸'}</span>
                          <span className="lrn-title">
                            Q{e.number ?? '?'} · {e.exam.title}
                          </span>
                        </button>
                        <span className="lrn-badges">
                          <span className={`tag ${e.reason === 'incorrect' ? 'tag-danger' : e.reason === 'partial' ? 'tag-warning' : ''}`}>{REASON_LABEL[e.reason as EntryReason]}</span>
                          {e.status === 'mastered' && <span className="tag tag-success">Mastered</span>}
                          {e.recurrence > 1 && <span className="tag">Missed {e.recurrence}×</span>}
                        </span>
                      </div>
                      <div className="lrn-entry-meta">
                        {e.topics.length > 0 && <span>{e.topics.join(', ')}</span>}
                        {e.tags.length > 0 && <span>Tags: {e.tags.join(', ')}</span>}
                        {e.note && !expanded && <span className="lrn-note-inline">Note: {e.note}</span>}
                      </div>
                      {expanded && (
                        <div id={`entry-${e.id}`}>
                          <EntryDetail
                            entry={e}
                            onChanged={(u) => setOverrides((o) => ({ ...o, [u.id]: u }))}
                            onRemoved={(id) => { setRemoved((r) => new Set(r).add(id)); topics.reload(); }}
                          />
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          <aside className="lrn-side no-print" aria-labelledby="weak-topics">
            <h2 id="weak-topics">Weak topics</h2>
            <p className="lrn-dim">Open entries per topic. A question with several topics is counted under each, so these counts are not added together.</p>
            {topics.loading && !topics.data && <Loading label="Loading topics…" />}
            {topics.message && <ErrorNotice message={topics.message} onRetry={topics.reload} />}
            {topics.data && topics.data.topics.length === 0 && <p className="lrn-dim">No open topics.</p>}
            {topics.data && topics.data.topics.length > 0 && (
              <table className="table lrn-topics">
                <caption className="sr-only">Open notebook entries per topic</caption>
                <thead><tr><th scope="col">Topic</th><th scope="col" className="num">Open</th><th scope="col"><span className="sr-only">Action</span></th></tr></thead>
                <tbody>
                  {topics.data.topics.map((t) => (
                    <tr key={t.topic}>
                      <th scope="row" className="stu-plain-th">{t.topic}</th>
                      <td className="num">{t.open_entries}</td>
                      <td>
                        <button type="button" className="btn btn-sm" disabled={t.topic === '(untagged)'} onClick={() => start({ topics: [t.topic], count: 10 })}>
                          Practise<span className="sr-only"> {t.topic}</span>
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <p className="lrn-dim"><Link to="/learning/practice">All practice sessions</Link></p>
          </aside>
        </div>
      )}
    </div>
  );
}
