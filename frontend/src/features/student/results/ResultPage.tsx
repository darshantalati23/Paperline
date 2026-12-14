import { Link, Navigate, useParams } from 'react-router';
import { PrintHeader } from '@/components/PrintHeader';
import { ErrorNotice, Loading } from '@/components/ui';
import { formatDateTime } from '@/lib/format';
import { studentApi, type AttemptResult } from '../api';
import { useLoad } from '../hooks';
import { submitReason } from '../labels';
import { PendingReviewNotice } from './common';
import { TABS, isTab, tabAvailability, type TabId } from './derive';
import { CompareTab } from './tabs/CompareTab';
import { OverviewTab } from './tabs/OverviewTab';
import { SectionsTab } from './tabs/SectionsTab';
import { TimeTab } from './tabs/TimeTab';
import { SolutionsView } from '../review/SolutionsView';

/** Shown when scores are not released yet: reassure and keep the receipt code at hand. */
function NotReleasedResult({ attemptId }: { attemptId: string }) {
  const { data: receipt } = useLoad((s) => studentApi.receipt(attemptId, s), [attemptId]);
  return (
    <div className="stu-doc">
      <p className="mb-2 text-sm"><Link to="/results">All results</Link></p>
      <h1>{receipt?.exam_title ?? 'Result'}</h1>
      <div className="notice notice-info mt-3" role="status">
        <p className="font-medium">Results are not released yet.</p>
        <p className="mt-1">Your attempt was submitted and is safely recorded. Your score will appear here once the administrators release it.</p>
      </div>
      {receipt && (
        <dl className="stu-defs tabular mt-4">
          <div><dt>Submitted</dt><dd>{formatDateTime(receipt.submitted_at)}</dd></div>
          <div><dt>Receipt code</dt><dd><code className="stu-code stu-code-sm">{receipt.receipt_code}</code></dd></div>
        </dl>
      )}
      <p className="mt-4 text-sm"><Link to={`/attempt/${attemptId}/receipt`}>View full receipt</Link></p>
    </div>
  );
}

function PendingReviewResult({ attemptId, title, message }: { attemptId: string; title: string; message?: string }) {
  return (
    <div className="stu-doc">
      <p className="mb-2 text-sm"><Link to="/results">All results</Link></p>
      <h1>{title}</h1>
      <div className="mt-3"><PendingReviewNotice message={message} /></div>
      <p className="mt-4 text-sm"><Link to={`/attempt/${attemptId}/receipt`}>View receipt</Link></p>
    </div>
  );
}

export function ResultPage() {
  const { attemptId = '', tab } = useParams();
  const { data, loading, message, apiError, reload } = useLoad((s) => studentApi.result(attemptId, s), [attemptId]);

  if (tab !== undefined && !isTab(tab)) return <Navigate to={`/results/${attemptId}`} replace />;
  const active: TabId = isTab(tab) ? tab : 'overview';

  if (loading && !data) return <Loading label="Loading result…" />;
  if (apiError?.code === 'results_not_released') return <NotReleasedResult attemptId={attemptId} />;
  if (data && data.result_state === 'pending_review') {
    return <PendingReviewResult attemptId={attemptId} title={data.attempt.exam_title} message={data.message} />;
  }
  if (!data) {
    const notSubmitted = apiError?.code === 'not_submitted';
    return (
      <div className="stu-doc">
        <ErrorNotice
          message={notSubmitted ? 'This attempt has not been submitted yet.' : message ?? 'Could not load the result.'}
          onRetry={notSubmitted ? undefined : reload}
        />
        <p className="mt-3 text-sm">
          {notSubmitted && <><Link to={`/attempt/${attemptId}`}>Return to the attempt</Link> · </>}
          <Link to="/results">All results</Link>
        </p>
      </div>
    );
  }

  const result = data as AttemptResult;
  const a = result.attempt;
  const availability = tabAvailability(result.visible);
  return (
    <div className="stu-result">
      <PrintHeader report="Result report" />
      <p className="mb-2 text-sm stu-noprint"><Link to="/results">All results</Link> · <Link to="/history">Performance history</Link></p>
      <header className="stu-result-head">
        <div className="min-w-0">
          <h1>{a.exam_title}</h1>
          <p className="mt-1 text-sm text-soft tabular">
            {a.number != null && <>Attempt {a.number} · </>}Submitted {formatDateTime(a.submitted_at)} · {submitReason(a.submit_reason)}
            {result.grade_revision && result.grade_revision.number > 1 && <> · Grade revision {result.grade_revision.number}</>}
          </p>
          <p className="stu-print-only text-sm">Marks are exact; viewing time is not solving time.</p>
        </div>
        <div className="flex flex-wrap gap-2 stu-noprint">
          <button type="button" className="btn" onClick={() => window.print()}>Print report</button>
          <Link className="btn" to={`/attempt/${a.id}/receipt`}>Receipt</Link>
        </div>
      </header>

      <nav className="stu-tabs stu-noprint" aria-label="Result sections">
        <ul>
          {TABS.map((t) => (
            <li key={t.id}>
              <Link
                to={t.id === 'overview' ? `/results/${a.id}` : `/results/${a.id}/${t.id}`}
                aria-current={active === t.id ? 'page' : undefined}
                className="stu-tab"
              >
                {t.label}
                {!availability[t.id].available && <span className="stu-tab-note"> (not released)</span>}
              </Link>
            </li>
          ))}
        </ul>
      </nav>

      <div className="stu-tab-body">
        <h2 className="stu-print-only stu-print-tab">{TABS.find((t) => t.id === active)?.label}</h2>
        {!availability[active].available && (
          <div className="notice notice-info mb-3" role="status">
            <p className="font-medium">{availability[active].reason}</p>
            <p className="mt-1">The administrators release each part separately.</p>
          </div>
        )}
        {active === 'overview' && <OverviewTab attemptId={a.id} result={result} />}
        {active === 'time' && availability.time.available && <TimeTab attemptId={a.id} result={result} />}
        {active === 'sections' && availability.sections.available && <SectionsTab attemptId={a.id} />}
        {active === 'compare' && availability.compare.available && <CompareTab attemptId={a.id} result={result} />}
        {active === 'solutions' && availability.solutions.available && <SolutionsView attemptId={a.id} />}
      </div>
    </div>
  );
}
