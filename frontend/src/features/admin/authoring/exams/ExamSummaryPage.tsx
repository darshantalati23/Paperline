/** /admin/exams/:id/summary — totals, structure, per-question table, issues, publish. */
import { Fragment, useState } from 'react';
import { Link, useParams } from 'react-router';
import { ExamTabs } from '../../shared/ExamTabs';
import { ErrorNotice, Loading } from '@/components/ui';
import { ApiError, errorMessage } from '@/lib/api';
import { formatDateTime, formatDuration, formatScore } from '@/lib/format';
import { useResource } from '@/lib/useResource';
import { QUESTION_TYPE_LABELS, type QuestionType } from '@/lib/types';
import { ConfirmDialog } from '../builder/Dialogs';
import { examApi } from '../client';
import type { Exam, PaperReport, SummaryIssue, SummaryNode } from '../types';

const typeList = (by: Record<string, number>) =>
  Object.entries(by).map(([t, n]) => `${n} ${QUESTION_TYPE_LABELS[t as QuestionType]?.replace(/ \(.*\)/, '') ?? t}`).join(', ') || '—';

export default function ExamSummaryPage() {
  const { examId = '' } = useParams();
  const report = useResource(() => examApi.summary(examId), [examId]);
  const examRes = useResource(() => examApi.get(examId), [examId]);
  const [confirm, setConfirm] = useState<'publish' | 'unpublish' | null>(null);
  const [busy, setBusy] = useState(false);
  const [blocked, setBlocked] = useState<SummaryIssue[] | null>(null);
  const [message, setMessage] = useState<{ kind: 'danger' | 'success'; text: string } | null>(null);

  const exam = examRes.data;
  const data = report.data;
  if ((report.loading && !data) || (examRes.loading && !exam)) return <Loading />;
  if (report.error || examRes.error || !data || !exam) {
    return <div className="p-6"><ErrorNotice message={report.error ?? examRes.error ?? 'Not found'} onRetry={() => { void report.reload(); void examRes.reload(); }} /></div>;
  }

  const hasAttempts = (exam.counts.attempts ?? 0) > 0;
  const act = async (kind: 'publish' | 'unpublish') => {
    setBusy(true);
    setBlocked(null);
    setMessage(null);
    try {
      if (kind === 'publish') {
        const r = await examApi.publish(examId);
        setMessage({ kind: 'success', text: `Published as version ${r.version}. Students can now see this examination according to its schedule.` });
      } else {
        await examApi.unpublish(examId);
        setMessage({ kind: 'success', text: 'Withdrawn. The examination is a draft again.' });
      }
      await Promise.all([report.reload(), examRes.reload()]);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'publish_blocked') {
        setBlocked(((err.details as { issues?: SummaryIssue[] })?.issues) ?? []);
        setMessage({ kind: 'danger', text: err.message });
      } else setMessage({ kind: 'danger', text: errorMessage(err) });
    } finally {
      setBusy(false);
      setConfirm(null);
    }
  };

  const errors = data.issues.filter((i) => i.level === 'error');
  const warnings = data.issues.filter((i) => i.level === 'warning');
  const canPublish = data.can_publish && exam.status === 'draft';

  return (
    <div>
      <ExamTabs examId={exam.id} title={exam.title} status={exam.status} />
      <main className="mx-auto grid max-w-6xl grid-cols-[minmax(0,1fr)] gap-7 px-4 py-6 sm:px-6">
        <PublishBar exam={exam} data={data} hasAttempts={hasAttempts} canPublish={canPublish} busy={busy} onAct={setConfirm} />
        {message && <p className={`notice notice-${message.kind}`} role={message.kind === 'danger' ? 'alert' : 'status'}>{message.text}</p>}
        {blocked && blocked.length > 0 && <IssueBlock title="Blocking the publish" issues={blocked} examId={examId} />}

        <section aria-labelledby="totals">
          <h2 id="totals" className="mb-2 text-lg">Totals</h2>
          <dl className="grid grid-cols-2 gap-x-6 gap-y-3 rounded-[6px] border border-line bg-sheet p-4 sm:grid-cols-4">
            <Stat label="Sections" value={`${data.totals.sections}${data.totals.subsections ? ` + ${data.totals.subsections} subsections` : ''}`} />
            <Stat label="Questions" value={String(data.totals.questions)} />
            <Stat label="Maximum marks" value={formatScore(data.totals.max_score)} />
            <Stat label="Missing solutions" value={String(data.totals.missing_solutions)} warn={data.totals.missing_solutions > 0} />
            <div className="col-span-2 sm:col-span-2">
              <dt className="text-xs text-mute">By type</dt>
              <dd className="text-sm">{typeList(data.totals.by_type)}</dd>
            </div>
            <div className="col-span-2 sm:col-span-2">
              <dt className="text-xs text-mute">Grading presets used</dt>
              <dd className="text-sm">{data.totals.presets.length ? data.totals.presets.map((p) => `${p.name} ×${p.count}`).join(' · ') : '—'}</dd>
            </div>
          </dl>
        </section>

        <section aria-labelledby="issues">
          <h2 id="issues" className="mb-2 text-lg">Checks</h2>
          {data.issues.length === 0 ? (
            <p className="notice notice-success">No problems found. The paper is ready to publish.</p>
          ) : (
            <div className="grid gap-3">
              {errors.length > 0 && <IssueBlock title={`${errors.length} error${errors.length === 1 ? '' : 's'} (block publishing)`} issues={errors} examId={examId} />}
              {warnings.length > 0 && <IssueBlock title={`${warnings.length} warning${warnings.length === 1 ? '' : 's'}`} issues={warnings} examId={examId} />}
            </div>
          )}
        </section>

        <section aria-labelledby="structure">
          <h2 id="structure" className="mb-2 text-lg">Structure</h2>
          <div className="table-wrap relative">
            <table className="table">
              <caption className="sr-only">Sections and subsections</caption>
              <thead><tr><th scope="col">Part</th><th scope="col" className="num">Questions</th><th scope="col">Types</th><th scope="col" className="num">Marks</th><th scope="col" className="num">Time</th></tr></thead>
              <tbody>
                {data.sections.map((s) => (
                  <Fragment key={s.id}>
                    <NodeRow node={s} />
                    {(s.subsections ?? []).map((c) => <NodeRow key={c.id} node={c} sub />)}
                  </Fragment>
                ))}
                {data.sections.length === 0 && <tr><td colSpan={5} className="text-center text-soft">No sections.</td></tr>}
              </tbody>
            </table>
          </div>
        </section>

        <section aria-labelledby="questions">
          <h2 id="questions" className="mb-2 text-lg">Questions</h2>
          <div className="table-wrap relative">
            <table className="table">
              <caption className="sr-only">Every question on the paper</caption>
              <thead>
                <tr><th scope="col" className="num">#</th><th scope="col">Question</th><th scope="col">Type</th><th scope="col">Preset</th><th scope="col" className="num">Marks</th><th scope="col">Key</th><th scope="col">Solution</th><th scope="col">Checks</th></tr>
              </thead>
              <tbody>
                {data.sections.flatMap((s) => [
                  <PartRow key={s.id} title={s.title} />,
                  ...s.questions.map((q) => <QRow key={q.item_id} q={q} examId={examId} />),
                  ...(s.subsections ?? []).flatMap((c) => [<PartRow key={c.id} title={`${s.title} › ${c.title}`} />, ...c.questions.map((q) => <QRow key={q.item_id} q={q} examId={examId} />)]),
                ])}
              </tbody>
            </table>
          </div>
        </section>
      </main>
      <ConfirmDialog
        open={confirm != null}
        title={confirm === 'publish' ? 'Publish this examination?' : 'Withdraw this examination?'}
        confirmLabel={confirm === 'publish' ? 'Publish' : 'Withdraw to draft'}
        busy={busy}
        onClose={() => setConfirm(null)}
        onConfirm={() => confirm && void act(confirm)}
      >
        {confirm === 'publish' ? (
          <p>A frozen copy of the paper is created. <strong>Published versions are immutable:</strong> once any student starts, the paper cannot change, and a corrected paper needs a duplicated examination.</p>
        ) : (
          <p>The examination returns to draft and disappears from the student catalogue. Possible only while nobody has started it.</p>
        )}
      </ConfirmDialog>
    </div>
  );
}

function Stat({ label, value, warn }: { label: string; value: string; warn?: boolean }) {
  return (
    <div>
      <dt className="text-xs text-mute">{label}</dt>
      <dd className={`text-lg font-semibold tabular ${warn ? 'text-warning' : ''}`}>{value}</dd>
    </div>
  );
}

function PublishBar({ exam, data, hasAttempts, canPublish, busy, onAct }: {
  exam: Exam; data: PaperReport; hasAttempts: boolean; canPublish: boolean; busy: boolean; onAct: (k: 'publish' | 'unpublish') => void;
}) {
  const reason =
    exam.status === 'closed' ? 'A closed examination cannot be published again. Duplicate it instead.'
    : exam.status === 'published' ? null
    : !data.can_publish ? `Fix ${data.error_count} error${data.error_count === 1 ? '' : 's'} before publishing.`
    : null;
  return (
    <section aria-label="Publication" className="rounded-[6px] border border-line bg-sheet p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="font-medium">
            {exam.status === 'published'
              ? `Published · version ${exam.published_version?.version ?? ''}${exam.published_at ? ` · ${formatDateTime(exam.published_at)}` : ''}`
              : exam.status === 'closed' ? 'Closed' : 'Draft, not visible to students'}
          </p>
          {exam.duration_seconds && <p className="text-sm text-soft">Duration {formatDuration(exam.duration_seconds)}</p>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link className="btn no-underline" to={`/admin/exams/${exam.id}/preview`}>Preview as a student</Link>
          {exam.status === 'published' && !hasAttempts && <button type="button" className="btn" disabled={busy} onClick={() => onAct('unpublish')}>Withdraw to draft</button>}
          {exam.status !== 'closed' && (
            <button type="button" className="btn btn-primary" disabled={!canPublish || busy} aria-describedby="publish-why" onClick={() => onAct('publish')}>
              {exam.status === 'published' ? 'Published' : 'Publish'}
            </button>
          )}
        </div>
      </div>
      <p id="publish-why" className="mt-2 text-xs text-soft">
        {reason ?? 'Publishing freezes a copy of the paper as an immutable version. Later edits to the draft never alter what students see.'}
        {exam.status === 'published' && hasAttempts && ' Students have started, so this version can no longer be withdrawn or replaced; duplicate the examination to publish a corrected paper.'}
      </p>
    </section>
  );
}

function NodeRow({ node, sub }: { node: SummaryNode; sub?: boolean }) {
  return (
    <tr>
      <td className={sub ? 'pl-7 text-soft' : 'font-medium'}>{node.title}</td>
      <td className="num">{node.question_count}</td>
      <td className="text-soft">{typeList(node.by_type)}</td>
      <td className="num">{formatScore(node.max_score)}</td>
      <td className="num">{!sub && node.duration_seconds ? formatDuration(node.duration_seconds) : ''}</td>
    </tr>
  );
}

function PartRow({ title }: { title: string }) {
  return <tr className="bg-wash"><th colSpan={8} scope="rowgroup" className="!bg-wash font-semibold">{title}</th></tr>;
}

function QRow({ q, examId }: { q: SummaryNode['questions'][number]; examId: string }) {
  return (
    <tr>
      <td className="num"><Link to={`/admin/exams/${examId}/build?q=${q.question_id}`} aria-label={`Open question ${q.number}`}>{q.number}</Link></td>
      <td className="max-w-[320px] truncate" title={q.title}>{q.title || 'Untitled'}</td>
      <td className="whitespace-nowrap">{QUESTION_TYPE_LABELS[q.type]?.replace(/ \(.*\)/, '')}</td>
      <td className="whitespace-nowrap text-soft" title={q.marking_summary ?? undefined}>{q.preset_ref ?? <span className="text-danger">none</span>}</td>
      <td className="num">{formatScore(q.max_score)}</td>
      <td>{q.has_answer_key ? 'Yes' : <span className="text-danger">No</span>}</td>
      <td>{q.has_solution ? 'Yes' : <span className="text-warning">No</span>}</td>
      <td className="whitespace-nowrap">
        {q.error_count > 0 && <span className="tag tag-danger">{q.error_count} error{q.error_count === 1 ? '' : 's'}</span>}{' '}
        {q.warning_count > 0 && <span className="tag tag-warning">{q.warning_count} warning{q.warning_count === 1 ? '' : 's'}</span>}
        {q.error_count + q.warning_count === 0 && <span className="text-mute">—</span>}
      </td>
    </tr>
  );
}

function IssueBlock({ title, issues, examId }: { title: string; issues: SummaryIssue[]; examId: string }) {
  const isError = issues[0]?.level === 'error';
  return (
    <div className={`notice ${isError ? 'notice-danger' : 'notice-warning'}`}>
      <h3 className="mb-1 text-sm font-semibold">{title}</h3>
      <ul className="grid gap-1">
        {issues.map((i, n) => (
          <li key={`${i.code}-${n}`} className="flex flex-wrap items-baseline gap-x-2">
            <span>{i.message}</span>
            {i.question_id ? (
              <Link className="text-xs" to={`/admin/exams/${examId}/build?q=${i.question_id}`}>Fix in builder</Link>
            ) : i.path === 'title' || i.path?.startsWith('timing') || i.path?.startsWith('policies') ? (
              <Link className="text-xs" to={`/admin/exams/${examId}/settings`}>Open settings</Link>
            ) : (
              <Link className="text-xs" to={`/admin/exams/${examId}/build`}>Open builder</Link>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
