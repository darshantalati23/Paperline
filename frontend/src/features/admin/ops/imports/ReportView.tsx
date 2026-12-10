import type { Finding } from '../types';

function FindingList({ items, kind }: { items: Finding[]; kind: 'error' | 'warning' }) {
  return (
    <ul className="ops-findings">
      {items.map((f, i) => (
        <li key={`${f.code}-${f.path}-${i}`} className={kind === 'error' ? 'is-error' : 'is-warning'}>
          <div>
            <span className={`tag ${kind === 'error' ? 'tag-danger' : 'tag-warning'}`}>{f.code}</span>{' '}
            <span>{f.message}</span>
          </div>
          <div className="ops-finding-where">
            {f.path && <code className="ops-path" title="File in the archive">{f.path}</code>}
            {f.field && <code className="ops-path" title="Field">{f.field}</code>}
            {f.question_id && <span className="text-xs text-mute">question <span className="mono">{f.question_id}</span></span>}
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Errors and warnings of a job, each with the file path and question it concerns. */
export function ReportView({ errors, warnings, invalid }: { errors: Finding[]; warnings: Finding[]; invalid: boolean }) {
  return (
    <section aria-labelledby="report-title" className="ops-block">
      <h2 id="report-title" className="text-lg">Validation report</h2>
      {errors.length === 0 && warnings.length === 0 && <p className="mt-1 text-sm">The archive passed every check.</p>}
      {errors.length > 0 && (
        <div className="mt-2">
          <h3>{errors.length} error{errors.length === 1 ? '' : 's'}</h3>
          <FindingList items={errors} kind="error" />
          {invalid && (
            <div className="notice notice-info mt-3">
              <strong>What to do:</strong> an archive with errors cannot be imported. Correct the files named above (the path shows
              where each problem is), build the ZIP again and upload it. You can discard this upload; nothing has been created.
            </div>
          )}
        </div>
      )}
      {warnings.length > 0 && (
        <div className="mt-4">
          <h3>{warnings.length} warning{warnings.length === 1 ? '' : 's'}</h3>
          <p className="ops-hint">Warnings do not block the import, but they often point at content to double-check.</p>
          <FindingList items={warnings} kind="warning" />
        </div>
      )}
    </section>
  );
}
