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
import { AREA_TITLES, groupIssues, issueLinks } from './summarySupport';

/** Columns hidden on phones so the table fits without sideways scrolling. */
const SECONDARY = 'hidden md:table-cell';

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
        {blocked && blocked.length > 0 && <IssueBlock title="Blocking the publish" issues={blocked} examId={examId} report={data} />}

        <section aria-labelledby="totals">
          <h2 id="totals" className="mb-2 text-lg">Totals</h2>
          <dl className="grid grid-cols-2 gap-x-6 gap-y-3 rounded-[6px] border border-line bg-sheet p-4 sm:grid-cols-4">
            <Stat label="Sections" value={`${data.totals.sections}${data.totals.subsections ? ` + ${data.totals.subsections} subsections` : ''}`} />
            <Stat label="Questions" value={String(data.totals.questions)} />
            <Stat label="Maximum marks" value={formatScore(data.totals.max_score)} />
            <Stat label="Minimum marks" value={data.totals.min_score == null ? 'unknown' : formatScore(data.totals.min_score)} warn={data.totals.min_score == null} />
            {data.totals.delivered && (
              <Stat
                label="Delivered to each student"
                value={`${data.totals.delivered.question_count} q · ${formatScore(data.totals.delivered.max_score)}`}
                hint={data.totals.delivered.question_count !== data.totals.questions || data.totals.delivered.max_score !== data.totals.max_score ? 'Pools, answer limits and section choice applied' : 'Same as the whole paper'}
              />
            )}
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
              <p className="text-sm text-soft">{errors.length} error{errors.length === 1 ? '' : 's'} (block publishing) and {warnings.length} warning{warnings.length === 1 ? '' : 's'}, grouped by where you fix them.</p>
              {groupIssues(data.issues).map((g) => (
                <IssueBlock key={g.area} title={AREA_TITLES[g.area]} issues={g.issues} examId={examId} report={data} />
              ))}
            </div>
          )}
          <ContentFindings data={data} examId={examId} />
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
                <tr>
                  <th scope="col" className="num">#</th><th scope="col">Question</th><th scope="col" className={SECONDARY}>Type</th><th scope="col" className={SECONDARY}>Preset</th>
                  <th scope="col" className={`num ${SECONDARY}`}>Min</th><th scope="col" className="num">Max</th><th scope="col" className={SECONDARY}>Variant</th>
                  <th scope="col" className={SECONDARY}>Key</th><th scope="col" className={SECONDARY}>Solution</th><th scope="col" className={SECONDARY}>Verified</th><th scope="col">Checks</th>
                </tr>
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

function Stat({ label, value, warn, hint }: { label: string; value: string; warn?: boolean; hint?: string }) {
  return (
    <div>
      <dt className="text-xs text-mute">{label}</dt>
      <dd className={`text-lg font-semibold tabular ${warn ? 'text-warning' : ''}`}>{value}</dd>
      {hint && <dd className="text-xs text-mute">{hint}</dd>}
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
          <a className="btn no-underline" href={`/api/admin/imports/export/${exam.id}`} download title="Download the paper as a Paperline ZIP archive (questions, solutions, images, grading presets)">Export ZIP</a>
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
  return <tr className="bg-wash"><th colSpan={11} scope="rowgroup" className="!bg-wash font-semibold">{title}</th></tr>;
}

const VERIFY_TAG: Record<string, string> = { verified: 'tag-forest', needs_review: 'tag-warning', unverified: '' };

function QRow({ q, examId }: { q: SummaryNode['questions'][number]; examId: string }) {
  return (
    <tr>
      <td className="num"><Link to={`/admin/exams/${examId}/build?q=${q.question_id}`} aria-label={`Open question ${q.number}`}>{q.number}</Link></td>
      <td className="max-w-[260px]">
        <span className="block truncate" title={q.title}>{q.title || 'Untitled'}</span>
        <span className="block break-all font-mono text-[11px] text-mute" title={`Question id ${q.question_id}`}>{q.external_id || q.question_id.slice(0, 8)}</span>
      </td>
      <td className={`whitespace-nowrap ${SECONDARY}`}>{QUESTION_TYPE_LABELS[q.type]?.replace(/ \(.*\)/, '')}</td>
      <td className={`whitespace-nowrap text-soft ${SECONDARY}`} title={q.marking_summary ?? undefined}>{q.preset_ref ?? <span className="text-danger">none</span>}</td>
      <td className={`num ${SECONDARY}`}>{q.min_score == null ? '—' : formatScore(q.min_score)}</td>
      <td className="num">{formatScore(q.max_score)}</td>
      <td className={SECONDARY}>{q.variant_key ? <span className="tag">{q.variant_key}</span> : <span className="text-mute">—</span>}{q.pin_position && <span className="tag tag-forest ml-1">pinned</span>}</td>
      <td className={SECONDARY}>{q.has_answer_key ? 'Yes' : <span className="text-danger">No</span>}</td>
      <td className={SECONDARY}>{q.has_solution ? 'Yes' : <span className="text-warning">No</span>}</td>
      <td className={SECONDARY}>{q.verification_status ? <span className={`tag ${VERIFY_TAG[q.verification_status] ?? ''}`}>{q.verification_status.replace('_', ' ')}</span> : '—'}</td>
      <td className="whitespace-nowrap">
        {q.error_count > 0 && <span className="tag tag-danger">{q.error_count} error{q.error_count === 1 ? '' : 's'}</span>}{' '}
        {q.warning_count > 0 && <span className="tag tag-warning">{q.warning_count} warning{q.warning_count === 1 ? '' : 's'}</span>}
        {q.error_count + q.warning_count === 0 && <span className="text-mute">—</span>}
      </td>
    </tr>
  );
}

function ContentFindings({ data, examId }: { data: PaperReport; examId: string }) {
  const dup = data.duplicates ?? [];
  const unv = data.unverified ?? [];
  const miss = data.missing_assets ?? [];
  if (!dup.length && !unv.length && !miss.length) return null;
  const q = (r: { question_id: string; number: number; external_id: string }) => (
    <Link key={r.question_id} className="mr-3 inline-block" to={`/admin/exams/${examId}/build?q=${r.question_id}`}>Question {r.number}{r.external_id ? ` (${r.external_id})` : ''}</Link>
  );
  return (
    <div className="mt-3 grid gap-3">
      {dup.length > 0 && (
        <div className="notice notice-warning">
          <h3 className="mb-1 text-sm font-semibold">Possible duplicates ({dup.length})</h3>
          <p className="mb-1 text-xs">Same text and options, ignoring case, spacing and Markdown markers. Students would see the same question twice.</p>
          <ul className="grid gap-1">{dup.map((d) => <li key={d.hash}>{d.items.map(q)}</li>)}</ul>
        </div>
      )}
      {unv.length > 0 && (
        <div className="notice notice-warning">
          <h3 className="mb-1 text-sm font-semibold">Questions not marked verified ({unv.length})</h3>
          <p className="mb-1 text-xs">Check the answer key and wording, then verify them in the question editor or the bank. This does not block publishing.</p>
          <ul className="grid gap-1">{unv.map((u) => <li key={u.item_id}>{q(u)}<span className="tag">{u.status.replace('_', ' ')}</span></li>)}</ul>
        </div>
      )}
      {miss.length > 0 && (
        <div className="notice notice-danger">
          <h3 className="mb-1 text-sm font-semibold">Missing images ({miss.length})</h3>
          <p className="text-xs">These images are referenced by questions or instructions but no longer exist. Re-upload them or edit the text. Asset ids: <span className="break-all font-mono">{miss.map((m) => m.asset_id).join(', ')}</span></p>
        </div>
      )}
    </div>
  );
}

function IssueBlock({ title, issues, examId, report }: { title: string; issues: SummaryIssue[]; examId: string; report: PaperReport }) {
  const hasError = issues.some((i) => i.level === 'error');
  const [all, setAll] = useState(false);
  const LIMIT = 8;
  const shown = all ? issues : issues.slice(0, LIMIT);
  return (
    <div className={`notice ${hasError ? 'notice-danger' : 'notice-warning'}`}>
      <h3 className="mb-1 text-sm font-semibold">{title} <span className="font-normal">({issues.length})</span></h3>
      <ul className="grid gap-1.5">
        {shown.map((i, n) => (
          <li key={`${i.code}-${n}`} className="flex flex-wrap items-baseline gap-x-2">
            <span className={`tag ${i.level === 'error' ? 'tag-danger' : 'tag-warning'}`}>{i.level}</span>
            <span className="min-w-0 break-words">{i.message}</span>
            <span className="flex flex-wrap gap-x-2 text-xs">
              {issueLinks(i, examId, report).map((l) => <Link key={l.label + l.to} to={l.to}>{l.label}</Link>)}
            </span>
          </li>
        ))}
      </ul>
      {issues.length > LIMIT && (
        <button type="button" className="btn btn-sm mt-2" aria-expanded={all} onClick={() => setAll((v) => !v)}>{all ? 'Show fewer' : `Show all ${issues.length}`}</button>
      )}
    </div>
  );
}
