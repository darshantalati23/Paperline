import type { ConsoleController } from '../hooks/useConsole';

/**
 * Fixed bottom bar. Labels are abbreviated on phones via CSS (`cbt-short`),
 * while the accessible name always carries the full wording.
 */
export function Footer({ c }: { c: ConsoleController }) {
  const key = c.currentKey;
  const resp = key ? c.responseOf(key) : null;
  const lock = key ? c.lockOf(key) : null;
  const locked = !!resp?.locked || (!!lock && lock.reason !== 'limit');
  const viewOnly = !!lock && lock.reason !== 'limit';
  const marked = !!resp?.marked;
  const forwardOnly = c.policies?.navigation.mode === 'forward_only';

  return (
    <footer className="cbt-footer" aria-label="Exam controls">
      <button
        type="button"
        className="cbt-fbtn is-mark"
        onClick={() => void c.markAndNext()}
        disabled={viewOnly}
        title={viewOnly ? lock!.message : undefined}
        aria-label={marked ? 'Remove review mark and go to next question' : 'Mark for review and go to next question'}
      >
        <span className="cbt-long">{marked ? 'Unmark Review & Next' : 'Mark for Review & Next'}</span>
        <span className="cbt-short" aria-hidden="true">{marked ? 'Unmark & Next' : 'Mark & Next'}</span>
      </button>
      <button
        type="button"
        className="cbt-fbtn"
        onClick={c.clearResponse}
        disabled={locked || !key}
        aria-label="Clear response"
        title={locked ? (lock?.message ?? 'This answer is locked') : undefined}
      >
        <span className="cbt-long">Clear Response</span>
        <span className="cbt-short" aria-hidden="true">Clear</span>
      </button>
      <button
        type="button"
        className="cbt-fbtn"
        onClick={() => void c.back()}
        disabled={!c.canGoBack}
        aria-label="Back to previous question"
        title={forwardOnly ? 'This exam allows forward movement only' : undefined}
      >
        Back
      </button>
      <button type="button" className="cbt-fbtn is-primary" onClick={() => void c.saveAndNext()} aria-label="Save and go to next question">
        <span className="cbt-long">Save &amp; Next</span>
        <span className="cbt-short" aria-hidden="true">Save &amp; Next</span>
      </button>
      <button type="button" className="cbt-fbtn is-submit" onClick={c.openSubmit} aria-label="Submit test">
        <span className="cbt-long">Submit Test</span>
        <span className="cbt-short" aria-hidden="true">Submit</span>
      </button>
    </footer>
  );
}
