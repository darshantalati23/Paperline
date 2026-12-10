/**
 * Paper builder: tree | question editor | grading & metadata.
 *
 * Responsive: three panes on desktop; on tablet the tree is a collapsible
 * drawer and grading sits below the editor; on phones a segmented control
 * shows one pane at a time (Paper / Question / Grading).
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router';
import { ErrorNotice, Loading } from '@/components/ui';
import { ApiError, errorMessage } from '@/lib/api';
import { ExamTabs } from '../../shared/ExamTabs';
import '../authoring.css';
import { loadCatalogue, suggestedPresetRef } from '../catalogue';
import { examApi, treeApi, type ItemBulkAction } from '../client';
import { defaultContent } from '../defaults';
import { Icon, ICONS, SaveStatus } from '../editor/common';
import { QuestionEditor } from '../editor/QuestionEditor';
import { GradingPanel } from '../grading/GradingPanel';
import { MetadataPanel } from '../grading/MetadataPanel';
import type { Exam, ExamTemplate, QuestionType, Tree, TreeItem, TreeNode } from '../types';
import { useQuestionDraft } from '../useQuestionDraft';
import { AddQuestionDialog, BankPickerDialog, ConfirmDialog, NodeDialog } from './Dialogs';
import { BulkBar, QuestionPropsDialog, type ResultLine } from './BulkBar';
import { allNodes, itemOfQuestion, itemsById, nodePath, numberItems, orderOf, replaceQuestion, splitGroups, toLayout, withGroupMembers } from './layout';
import { PaperTree } from './PaperTree';

type Segment = 'paper' | 'question' | 'grading';
const isNarrow = () => window.matchMedia('(max-width: 1099px)').matches;

export default function ExamBuilderPage() {
  const { examId = '' } = useParams();
  const [params, setParams] = useSearchParams();
  const selected = params.get('q');

  const [exam, setExam] = useState<Exam | null>(null);
  const [tree, setTree] = useState<Tree | null>(null);
  const [template, setTemplate] = useState<ExamTemplate | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: 'danger' | 'info'; text: string } | null>(null);
  // A deep link (?q=, e.g. from the Summary's question list) opens straight on the question on phones.
  const [segment, setSegment] = useState<Segment>(selected ? 'question' : 'paper');
  const [treeOpen, setTreeOpen] = useState(() => !isNarrow());
  const [addTarget, setAddTarget] = useState<string | null>(null);
  const [bankTarget, setBankTarget] = useState<string | null>(null);
  const [editNode, setEditNode] = useState<TreeNode | null>(null);
  const [removeItem, setRemoveItem] = useState<TreeItem | null>(null);
  const [saving, setSaving] = useState(false);
  const [lastFailed, setLastFailed] = useState(false);
  const [selection, setSelection] = useState<Set<string>>(new Set());
  const [bulkResults, setBulkResults] = useState<ResultLine[] | null>(null);
  const [bulkNotes, setBulkNotes] = useState<string[]>([]);
  const [bulkRemove, setBulkRemove] = useState(false);
  const [propsOpen, setPropsOpen] = useState(false);

  const load = useCallback(async () => {
    try {
      const [e, t, templates] = await Promise.all([examApi.get(examId), examApi.tree(examId), examApi.templates()]);
      setExam(e);
      setTree(t);
      setTemplate(templates.find((x) => x.key === e.template_key) ?? null);
      setLoadError(null);
    } catch (err) {
      setLoadError(errorMessage(err));
    }
  }, [examId]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { void loadCatalogue().catch(() => undefined); }, []);

  // Deep link from the Summary (?node=<id>) opens that part's settings.
  const nodeParam = params.get('node');
  useEffect(() => {
    if (!nodeParam || !tree) return;
    const n = allNodes(tree).find((x) => x.id === nodeParam);
    if (n) setEditNode(n);
    setParams((p) => { const next = new URLSearchParams(p); next.delete('node'); return next; }, { replace: true });
  }, [nodeParam, tree, setParams]);

  const draft = useQuestionDraft(selected, (q) => setTree((t) => (t ? replaceQuestion(t, q) : t)));

  const readOnly = exam?.status === 'closed';
  const published = exam?.status === 'published';

  const select = useCallback(
    async (questionId: string | null) => {
      if (questionId === selected) return;
      const ok = await draft.flush();
      if (!ok && !window.confirm('The current question has changes that could not be saved. Switch anyway and lose them?')) return;
      setParams(questionId ? { q: questionId } : {}, { replace: true });
      if (questionId) {
        setSegment('question');
        if (isNarrow()) setTreeOpen(false);
      }
    },
    [draft, selected, setParams],
  );

  /** Run a tree mutation; any server rejection reloads the authoritative state. */
  const mutate = useCallback(
    async (fn: () => Promise<Tree>, optimistic?: Tree) => {
      setNotice(null);
      setLastFailed(false);
      if (optimistic) setTree(optimistic);
      setSaving(true);
      try {
        setTree(await fn());
      } catch (err) {
        setLastFailed(true);
        const stale = err instanceof ApiError && err.code === 'stale_layout';
        setNotice({
          kind: stale ? 'info' : 'danger',
          text: stale ? 'The paper was changed in another tab, so it has been reloaded. Repeat your last change if needed.' : errorMessage(err),
        });
        await load();
      } finally {
        setSaving(false);
      }
    },
    [load],
  );

  const applyLayout = useCallback(
    (next: Tree, notes: string[] = []) => {
      setBulkNotes(notes);
      return mutate(() => treeApi.layout(examId, toLayout(next)), next);
    },
    [examId, mutate],
  );

  const addNode = (parentId: string | null) =>
    mutate(async () => {
      const res = await treeApi.addNode(examId, { parent_id: parentId, title: parentId ? 'New subsection' : 'New section' });
      const created = allNodes(res).find((n) => n.id === res.created_id);
      if (created) setEditNode(created);
      return res;
    });

  const createQuestion = async (type: QuestionType) => {
    if (!addTarget) return;
    const catalogue = await loadCatalogue().catch(() => null);
    const preset = suggestedPresetRef(type, template?.suggested_presets ?? {}, catalogue);
    const { question, tree: next } = await treeApi.createQuestion(examId, addTarget, { type, title: '', content_md: '', ...defaultContent(type), preset });
    setTree(next);
    await select(question.id);
  };

  const pin = (item: TreeItem) => mutate(() => treeApi.patchItem(examId, item.item_id, { pin_position: !item.pin_position }));
  const confirmRemove = async () => {
    if (!removeItem) return;
    const wasSelected = removeItem.question.id === selected;
    const item = removeItem;
    setRemoveItem(null);
    await mutate(() => treeApi.removeItem(examId, item.item_id));
    if (wasSelected) setParams({}, { replace: true });
  };

  const numbers = useMemo(() => (tree ? numberItems(tree) : {}), [tree]);
  const moveTargets = useMemo(() => (tree ? allNodes(tree).map((n) => ({ id: n.id, label: nodePath(tree, n.id) })) : []), [tree]);
  const brokenGroups = useMemo(() => (tree ? splitGroups(tree) : []), [tree]);

  // Selection follows the tree: drop items that no longer exist.
  useEffect(() => {
    if (!tree) return;
    const all = new Set(orderOf(tree));
    setSelection((s) => (Array.from(s).every((i) => all.has(i)) ? s : new Set(Array.from(s).filter((i) => all.has(i)))));
  }, [tree]);

  const selectedIds = (): string[] => (tree ? orderOf(tree).filter((i) => selection.has(i)) : []);
  const labelOfItem = (id: string) => {
    const it = tree ? itemsById(tree)[id] : undefined;
    return it ? `Q${numbers[id]}${it.question.title ? ` ${it.question.title}` : ''}` : id;
  };

  const bulkItems = async (action: ItemBulkAction, extra: { node_id?: string; variant_key?: string } = {}) => {
    if (!tree) return;
    let ids = selectedIds();
    const notes: string[] = [];
    if (action === 'move') {
      const grown = withGroupMembers(tree, ids);
      if (grown.added) notes.push(`${grown.added} more question${grown.added === 1 ? '' : 's'} moved with the selection because passage questions stay together.`);
      ids = grown.ids;
    }
    setBulkNotes(notes);
    setBulkResults(null);
    let outcome: ResultLine[] | null = null;
    await mutate(async () => {
      try {
        const r = await treeApi.bulkItems(examId, { item_ids: ids, action, ...extra });
        outcome = ids.map((id) => ({ id, label: labelOfItem(id), ok: true }));
        return r.tree;
      } catch (err) {
        outcome = ids.map((id) => ({ id, label: labelOfItem(id), ok: false, message: errorMessage(err) }));
        throw err;
      }
    });
    setBulkResults(outcome);
    if (action === 'move') setSelection(new Set(ids));
  };
  const duplicateSelected = async () => {
    const ids = selectedIds();
    setBulkNotes([]);
    setBulkResults(null);
    let outcome: ResultLine[] | null = null;
    let created: string[] = [];
    await mutate(async () => {
      try {
        const r = await treeApi.duplicateItems(examId, ids);
        created = r.created_item_ids;
        outcome = ids.map((id) => ({ id, label: labelOfItem(id), ok: true }));
        return r.tree;
      } catch (err) {
        outcome = ids.map((id) => ({ id, label: labelOfItem(id), ok: false, message: errorMessage(err) }));
        throw err;
      }
    });
    setBulkResults(outcome);
    if (created.length) setSelection(new Set(created));
  };
  const confirmBulkRemove = async () => {
    setBulkRemove(false);
    const ids = selectedIds();
    const open = selectedItem && ids.includes(selectedItem.item_id);
    await bulkItems('remove');
    setSelection(new Set());
    if (open) setParams({}, { replace: true });
  };
  const selectedItem = tree ? itemOfQuestion(tree, selected) : undefined;
  const target = (id: string | null) => (tree && id ? nodePath(tree, id) : '');

  if (loadError) return <div className="p-6"><ErrorNotice message={loadError} onRetry={() => void load()} /></div>;
  if (!exam || !tree) return <Loading label="Opening the paper…" />;

  const sectional = exam.sectional_timing;
  const hasNothing = tree.sections.every((s) => s.items.length === 0 && (s.subsections ?? []).every((c) => c.items.length === 0));

  return (
    <div className="au-studio">
      <ExamTabs examId={exam.id} title={exam.title} status={exam.status} />
      {(readOnly || published) && (
        <div className="notice notice-info mx-4 mt-2 sm:mx-6">
          {readOnly
            ? 'This examination is closed and cannot be edited. Duplicate it from the examination list to make changes.'
            : `Published version ${exam.published_version?.version ?? ''} is frozen. Edits here change the draft only; ${exam.counts.attempts ? 'attempts have started, so duplicate the examination to publish a revised paper.' : 'publish again from the Summary to release them.'}`}
        </div>
      )}
      {brokenGroups.length > 0 && !readOnly && (
        <div className="notice notice-warning mx-4 mt-2 sm:mx-6" role="status">
          {brokenGroups.length} passage group{brokenGroups.length === 1 ? ' is' : 's are'} split apart (probably imported or edited elsewhere). Move one of its questions to put them back together; the Summary lists this as an error until then.
        </div>
      )}
      {notice && (
        <div className={`notice notice-${notice.kind} mx-4 mt-2 flex items-center justify-between gap-2 sm:mx-6`} role={notice.kind === 'danger' ? 'alert' : 'status'}>
          <span>{notice.text}</span>
          <button type="button" className="btn btn-sm btn-quiet" onClick={() => setNotice(null)}>Dismiss</button>
        </div>
      )}

      <div className="au-segment" role="tablist" aria-label="Builder sections">
        {(['paper', 'question', 'grading'] as Segment[]).map((s) => (
          <button key={s} type="button" role="tab" aria-selected={segment === s} onClick={() => setSegment(s)}>
            {s === 'paper' ? 'Paper' : s === 'question' ? 'Question' : 'Grading'}
          </button>
        ))}
      </div>

      <div className="au-panes" data-seg={segment}>
        <aside className="au-pane au-pane-tree" data-open={treeOpen} aria-label="Paper outline">
          <div className="flex items-center justify-between gap-2 border-b border-line px-3 py-2">
            <span className="au-section-title">Paper <span className="font-normal text-mute tabular">· {Object.keys(numbers).length} questions</span></span>
            <span className={`au-status ${lastFailed ? 'au-status-error' : saving ? 'au-status-dirty' : 'au-status-saved'}`} role="status" aria-live="polite">
              {saving ? 'Saving…' : lastFailed ? 'Last change failed; reloaded' : 'Saved'}
            </span>
          </div>
          {!readOnly && (
            <BulkBar
              count={selection.size}
              total={Object.keys(numbers).length}
              targets={moveTargets}
              busy={saving}
              results={bulkResults}
              notices={bulkNotes}
              onClear={() => setSelection(new Set())}
              onSelectAll={() => setSelection(new Set(orderOf(tree)))}
              onMove={(nodeId) => void bulkItems('move', { node_id: nodeId })}
              onPin={(on) => void bulkItems(on ? 'pin' : 'unpin')}
              onRemove={() => setBulkRemove(true)}
              onDuplicate={() => void duplicateSelected()}
              onVariant={(key) => void bulkItems('set_variant', { variant_key: key })}
              onProps={() => setPropsOpen(true)}
              onDismiss={() => { setBulkResults(null); setBulkNotes([]); }}
            />
          )}
          <PaperTree
            tree={tree}
            selectedQuestionId={selected}
            readOnly={Boolean(readOnly)}
            sectional={sectional}
            onSelect={(id) => void select(id)}
            onLayout={(next, notes) => void applyLayout(next, notes)}
            selection={selection}
            onSelection={setSelection}
            onVariant={(i, key) => void mutate(() => treeApi.patchItem(examId, i.item_id, { variant_key: key }))}
            onAddQuestion={setAddTarget}
            onAddFromBank={setBankTarget}
            onAddNode={(p) => void addNode(p)}
            onEditNode={setEditNode}
            onPin={(i) => void pin(i)}
            onRemove={setRemoveItem}
          />
        </aside>

        <main className="au-pane au-pane-editor" aria-label="Question editor">
          <div className="au-pane-inner">
            <div className="mb-3 flex flex-wrap items-center gap-2 border-b border-line pb-2">
              <button type="button" className="btn btn-sm au-drawer-btn" aria-expanded={treeOpen} onClick={() => setTreeOpen((o) => !o)}>
                <Icon d={ICONS.chevronR} /> {treeOpen ? 'Hide' : 'Show'} paper outline
              </button>
              {selectedItem && (
                <h2 className="text-base">
                  Question {numbers[selectedItem.item_id]}{' '}
                  <span className="ml-2 text-sm font-normal text-mute">{target(tree.sections.flatMap((s) => [s, ...(s.subsections ?? [])]).find((n) => n.items.includes(selectedItem))?.id ?? null)}</span>
                </h2>
              )}
              <span className="ml-auto flex items-center gap-3">
                <SaveStatus state={draft.state} error={draft.saveError} onRetry={draft.retry} onReload={draft.reload} />
                {selected && <Link className="text-sm" to={`/admin/questions/${selected}`}>Open in bank</Link>}
              </span>
            </div>
            {draft.loadError && <ErrorNotice message={draft.loadError} />}
            {draft.state === 'conflict' && (
              <div className="notice notice-danger mb-3" role="alert">
                This question was changed in another tab or by someone else, so your latest edits were not saved. Reload the latest version to continue (your unsaved edits will be discarded).
              </div>
            )}
            {!selected ? (
              <div className="mx-auto max-w-md py-10 text-center">
                <p className="font-medium">{hasNothing ? 'This paper has no questions yet' : 'Select a question'}</p>
                <p className="mt-1 text-sm text-soft">
                  {hasNothing
                    ? 'Add a new question or pick existing ones from the question bank, using the ⋯ menu beside a section.'
                    : 'Choose a question from the paper outline to edit its text, answer, solution and grading.'}
                </p>
                {hasNothing && !readOnly && tree.sections[0] && (
                  <div className="mt-4 flex flex-wrap justify-center gap-2">
                    <button type="button" className="btn btn-primary" onClick={() => setAddTarget((tree.sections[0].subsections?.[0] ?? tree.sections[0]).id)}>Add a question</button>
                    <button type="button" className="btn" onClick={() => setBankTarget((tree.sections[0].subsections?.[0] ?? tree.sections[0]).id)}>Add from bank</button>
                  </div>
                )}
                {isNarrow() && !treeOpen && <button type="button" className="btn btn-sm mt-3 au-drawer-btn" onClick={() => setTreeOpen(true)}>Show paper outline</button>}
              </div>
            ) : draft.loading || !draft.fields ? (
              <Loading label="Loading question…" />
            ) : (
              <QuestionEditor key={selected} draft={draft} />
            )}
          </div>
        </main>

        <aside className="au-pane au-pane-grading" aria-label="Grading and details">
          <div className="au-pane-inner">
            {draft.question && draft.fields ? (
              <>
                <h2 className="mb-3 text-base">Grading</h2>
                <GradingPanel draft={draft} />
                <h2 className="au-group mb-3 text-base">Details</h2>
                <MetadataPanel draft={draft} />
              </>
            ) : (
              <p className="text-sm text-soft">Grading, marks and details appear here once a question is selected.</p>
            )}
          </div>
        </aside>
      </div>

      <AddQuestionDialog open={addTarget != null} onClose={() => setAddTarget(null)} onCreate={createQuestion} targetLabel={target(addTarget)} />
      <BankPickerDialog
        open={bankTarget != null}
        onClose={() => setBankTarget(null)}
        examId={examId}
        targetLabel={target(bankTarget)}
        onAdd={async (ids) => {
          if (bankTarget) setTree(await treeApi.addItems(examId, bankTarget, ids));
        }}
      />
      <NodeDialog
        node={editNode ? allNodes(tree).find((n) => n.id === editNode.id) ?? editNode : null}
        sectional={sectional}
        onClose={() => setEditNode(null)}
        onSave={async (id, body) => setTree(await treeApi.patchNode(examId, id, body))}
        onDelete={async (n) => {
          const had = allNodes(tree).find((x) => x.id === n.id);
          setTree(await treeApi.deleteNode(examId, n.id));
          if (had && [had, ...(had.subsections ?? [])].some((x) => x.items.some((i) => i.question.id === selected))) setParams({}, { replace: true });
        }}
      />
      <QuestionPropsDialog
        open={propsOpen}
        questionIds={tree ? Array.from(selection).map((i) => itemsById(tree)[i]?.question.id).filter(Boolean) : []}
        labelOf={(qid) => {
          const it = tree ? Object.values(itemsById(tree)).find((x) => x.question.id === qid) : undefined;
          return it ? labelOfItem(it.item_id) : qid;
        }}
        onClose={() => setPropsOpen(false)}
        onApplied={() => void load()}
      />
      <ConfirmDialog
        open={bulkRemove}
        title={`Remove ${selection.size} question${selection.size === 1 ? '' : 's'} from this paper?`}
        confirmLabel="Remove from paper"
        danger
        onClose={() => setBulkRemove(false)}
        onConfirm={() => void confirmBulkRemove()}
      >
        <p>The questions stay in the question bank and in any other examination that uses them.</p>
      </ConfirmDialog>
      <ConfirmDialog
        open={removeItem != null}
        title="Remove from this paper?"
        confirmLabel="Remove from paper"
        danger
        onClose={() => setRemoveItem(null)}
        onConfirm={() => void confirmRemove()}
      >
        <p>The question stays in the question bank and in any other examination that uses it.</p>
      </ConfirmDialog>
    </div>
  );
}
