import { Link, useParams } from 'react-router';
import { ErrorNotice, Loading } from '@/components/ui';
import { formatDateTime } from '@/lib/format';
import { studentApi } from '../api';
import { useLoad } from '../hooks';
import { submitReason } from '../labels';
import { SectionScoreChart, TimeAllocationChart } from './Charts';
import { CohortSection, ScoreSummary, SectionTable, TopicTable } from './ResultSections';

/** Shown when scores are not released yet: reassure and keep the receipt code at hand. */
function PendingResult({ attemptId }: { attemptId: string }) {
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

export function ResultPage() {
  const { attemptId = '' } = useParams();
  const { data: result, loading, message, apiError, reload } = useLoad((s) => studentApi.result(attemptId, s), [attemptId]);

  if (loading && !result) return <Loading label="Loading result…" />;
  if (apiError?.code === 'results_not_released') return <PendingResult attemptId={attemptId} />;
  if (!result) {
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

  const a = result.attempt;
  return (
    <div className="stu-result">
      <p className="mb-2 text-sm"><Link to="/results">All results</Link></p>
      <header className="stu-result-head">
        <div className="min-w-0">
          <h1>{a.exam_title}</h1>
          <p className="mt-1 text-sm text-soft tabular">
            Submitted {formatDateTime(a.submitted_at)} · {submitReason(a.submit_reason)}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link className="btn" to={`/attempt/${a.id}/receipt`}>Receipt</Link>
          <ReviewLink attemptId={a.id} />
        </div>
      </header>

      <ScoreSummary result={result} />
      <CohortSection result={result} />
      <SectionTable result={result} />

      <section aria-labelledby="h-charts" className="stu-block">
        <h2 id="h-charts">Charts</h2>
        <div className="stu-charts">
          <SectionScoreChart result={result} />
          <TimeAllocationChart result={result} />
        </div>
      </section>

      <TopicTable result={result} />
    </div>
  );
}

/** The review is only offered once solutions are released (the API answers 403 otherwise). */
function ReviewLink({ attemptId }: { attemptId: string }) {
  const { data } = useLoad((s) => studentApi.results(s), []);
  const row = data?.results.find((r) => r.attempt_id === attemptId);
  if (!row) return null;
  return row.solutions_released ? (
    <Link className="btn btn-primary" to={`/results/${attemptId}/review`}>Review questions and solutions</Link>
  ) : (
    <span className="text-sm text-mute self-center">Solutions have not been released yet.</span>
  );
}
