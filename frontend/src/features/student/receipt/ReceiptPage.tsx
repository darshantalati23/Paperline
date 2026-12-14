import { useRef, useState } from 'react';
import { Link, useParams } from 'react-router';
import { PrintHeader } from '@/components/PrintHeader';
import { ErrorNotice, Loading } from '@/components/ui';
import { ApiError } from '@/lib/api';
import { formatDateTime, formatTime, userTimeZone } from '@/lib/format';
import { studentApi } from '../api';
import { useLoad } from '../hooks';
import { submitReason } from '../labels';

/** Copy text with the async clipboard API, falling back to a selection copy. */
async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

export function ReceiptPage() {
  const { attemptId = '' } = useParams();
  const { data: r, loading, message, apiError, reload } = useLoad((s) => studentApi.receipt(attemptId, s), [attemptId]);
  const [copied, setCopied] = useState<string | null>(null);
  const codeRef = useRef<HTMLElement>(null);

  if (loading && !r) return <Loading label="Loading receipt…" />;
  if (!r) {
    const notSubmitted = apiError?.code === 'not_submitted';
    return (
      <div className="stu-doc">
        <ErrorNotice
          message={notSubmitted ? 'This attempt has not been submitted yet, so there is no receipt.' : message ?? 'Could not load the receipt.'}
          onRetry={notSubmitted || apiError instanceof ApiError && apiError.status === 404 ? undefined : reload}
        />
        <p className="mt-3 text-sm">
          {notSubmitted && <><Link to={`/attempt/${attemptId}`}>Return to the attempt</Link> · </>}
          <Link to="/exams">Back to examinations</Link>
        </p>
      </div>
    );
  }

  async function copy(label: string, value: string) {
    const ok = await copyText(value);
    if (!ok && codeRef.current) {
      // Select the code so Ctrl+C works when the clipboard API is unavailable.
      const range = document.createRange();
      range.selectNodeContents(codeRef.current);
      const sel = window.getSelection();
      sel?.removeAllRanges();
      sel?.addRange(range);
    }
    setCopied(ok ? `${label} copied` : 'Press Ctrl+C to copy the selected code');
    window.setTimeout(() => setCopied(null), 3000);
  }

  return (
    <article className="stu-doc stu-receipt" aria-labelledby="receipt-h">
      <p className="mb-2 text-sm stu-noprint"><Link to="/exams">Back to examinations</Link></p>
      <PrintHeader report="Submission receipt" />
      <p className="eyebrow stu-noprint">Submission receipt</p>
      <h1 id="receipt-h" className="mt-1">{r.exam_title}</h1>
      <p className="mt-1 text-soft">Your attempt has been submitted and recorded. Keep this receipt as proof of submission.</p>

      <div className="stu-code-box">
        <span className="eyebrow">Receipt code</span>
        <div className="flex flex-wrap items-center gap-3">
          <code ref={codeRef} className="stu-code" aria-label={`Receipt code ${r.receipt_code.split('').join(' ')}`}>
            {r.receipt_code}
          </code>
          <button type="button" className="btn btn-sm stu-noprint" onClick={() => void copy('Code', r.receipt_code)}>
            Copy code
          </button>
        </div>
        <p className="text-xs text-mute stu-noprint" role="status" aria-live="polite">{copied ?? ' '}</p>
      </div>

      <dl className="stu-defs tabular">
        <div><dt>Submitted</dt><dd>{formatDateTime(r.submitted_at)} <span className="text-mute">({userTimeZone}, {formatTime(r.submitted_at)})</span></dd></div>
        <div><dt>How it ended</dt><dd>{submitReason(r.reason)}</dd></div>
        <div><dt>Questions answered</dt><dd>{r.answered} of {r.total_questions}</dd></div>
        <div><dt>Marked for review</dt><dd>{r.marked_for_review}</dd></div>
        <div>
          <dt>Response digest ({r.digest_algorithm.toUpperCase()})</dt>
          <dd>
            <code className="stu-digest">{r.responses_digest}</code>
            <button type="button" className="btn btn-sm btn-quiet stu-noprint" onClick={() => void copy('Digest', r.responses_digest)}>
              Copy
            </button>
          </dd>
        </div>
      </dl>
      <p className="text-xs text-mute">
        The digest is a fingerprint of your final answers. If your answers are ever questioned, it shows they have not changed since submission.
      </p>

      <section className="stu-block" aria-labelledby="next-h">
        <h2 id="next-h">What happens next</h2>
        <p className="text-sm">
          Your attempt is graded automatically. Results appear on your Results page once the administrators release them;
          solutions may be released separately, later.
        </p>
        <div className="mt-3 flex flex-wrap gap-2 stu-noprint">
          <Link className="btn btn-primary" to={`/results/${r.attempt_id}`}>Check result</Link>
          <button type="button" className="btn" onClick={() => window.print()}>Print receipt</button>
          <Link className="btn btn-quiet" to="/results">All results</Link>
        </div>
      </section>
    </article>
  );
}
