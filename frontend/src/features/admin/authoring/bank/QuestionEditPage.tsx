/** /admin/questions/new and /admin/questions/:id — standalone editor reusing the builder's panels. */
import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { AdminPage } from '@/app/layouts';
import { ErrorNotice, Loading, PageHeader } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { QUESTION_TYPE_LABELS, type QuestionType } from '@/lib/types';
import '../authoring.css';
import { QUESTION_TYPES } from '../builder/Dialogs';
import { loadCatalogue, suggestedPresetRef } from '../catalogue';
import { questionApi } from '../client';
import { TYPE_HINTS, defaultContent } from '../defaults';
import { SaveStatus } from '../editor/common';
import { QuestionEditor } from '../editor/QuestionEditor';
import { GradingPanel } from '../grading/GradingPanel';
import { MetadataPanel } from '../grading/MetadataPanel';
import { useQuestionDraft } from '../useQuestionDraft';
import { VerificationPanel } from './VerificationPanel';

function NewQuestion() {
  const navigate = useNavigate();
  const [busy, setBusy] = useState<QuestionType | null>(null);
  const [error, setError] = useState<string | null>(null);
  const create = async (type: QuestionType) => {
    setBusy(type);
    setError(null);
    try {
      const catalogue = await loadCatalogue().catch(() => null);
      const q = await questionApi.create({ type, title: '', content_md: '', ...defaultContent(type), preset: suggestedPresetRef(type, {}, catalogue) });
      navigate(`/admin/questions/${q.id}`, { replace: true });
    } catch (e) {
      setError(errorMessage(e));
      setBusy(null);
    }
  };
  return (
    <AdminPage>
      <PageHeader title="New question" back={<Link to="/admin/questions">&larr; Question bank</Link>} description="Choose the question type. It is created immediately and saved as you edit." />
      {error && <ErrorNotice message={error} />}
      <ul className="grid gap-2 sm:grid-cols-2" aria-label="Question types">
        {QUESTION_TYPES.map((t) => (
          <li key={t}>
            <button type="button" disabled={busy != null} onClick={() => void create(t)} className="w-full cursor-pointer rounded-[6px] border border-line bg-sheet p-3 text-left hover:border-forest focus-visible:border-forest disabled:opacity-60">
              <span className="block font-medium">{QUESTION_TYPE_LABELS[t]}</span>
              <span className="block text-sm text-soft">{busy === t ? 'Creating…' : TYPE_HINTS[t]}</span>
            </button>
          </li>
        ))}
      </ul>
    </AdminPage>
  );
}

export default function QuestionEditPage() {
  const { questionId } = useParams();
  const draft = useQuestionDraft(questionId ?? null);
  if (!questionId) return <NewQuestion />;
  return (
    <AdminPage wide>
      <PageHeader
        back={<Link to="/admin/questions" onClick={() => void draft.flush()}>&larr; Question bank</Link>}
        title={draft.fields?.title || 'Question'}
        description={draft.question ? QUESTION_TYPE_LABELS[draft.question.type] : undefined}
        actions={<SaveStatus state={draft.state} error={draft.saveError} onRetry={draft.retry} onReload={draft.reload} />}
      />
      {draft.loadError && <ErrorNotice message={draft.loadError} />}
      {draft.state === 'conflict' && (
        <p className="notice notice-danger mb-3" role="alert">This question was changed elsewhere, so your latest edits were not saved. Reload the latest version to continue.</p>
      )}
      {draft.loading || !draft.fields ? (draft.loadError ? null : <Loading />) : (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
          <div className="min-w-0"><QuestionEditor draft={draft} /></div>
          <aside className="grid content-start gap-5" aria-label="Grading and details">
            <VerificationPanel questionId={questionId} revision={draft.question?.revision} />
            <section className="panel p-4"><h2 className="mb-3 text-base">Grading</h2><GradingPanel draft={draft} /></section>
            <section className="panel p-4"><h2 className="mb-3 text-base">Details</h2><MetadataPanel draft={draft} /></section>
          </aside>
        </div>
      )}
    </AdminPage>
  );
}
