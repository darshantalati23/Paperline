import { formatDateTime } from '@/lib/format';
import type { Preset, PresetVersion, StrategyInfo } from '../types';

/** Immutable versions, newest first. "Load into editor" copies a version's policy as the basis of a new one. */
export function VersionHistory({
  preset,
  strategies,
  onLoad,
}: {
  preset: Preset;
  strategies: StrategyInfo[];
  onLoad: (v: PresetVersion) => void;
}) {
  const label = (key: string) => strategies.find((s) => s.key === key)?.label ?? key;
  const versions = [...preset.versions].sort((a, b) => b.version - a.version);
  return (
    <section aria-labelledby="history-title" className="ops-block">
      <h2 id="history-title" className="text-lg">Version history</h2>
      <p className="ops-hint">
        Versions are immutable. Questions reference a version (<span className="mono">{preset.key}@N</span>), so changing the grading
        of a preset always creates the next version and exams already published keep the exact behaviour they were built with.
      </p>
      <div className="table-wrap mt-2">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">Version</th>
              <th scope="col">Strategy</th>
              <th scope="col">Student-facing summary</th>
              <th scope="col" className="num">Used by</th>
              <th scope="col">Created</th>
              <th scope="col">Policy and parameters</th>
              <th scope="col"><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {versions.map((v) => (
              <tr key={v.id}>
                <td className="mono">
                  v{v.version} {v.version === preset.latest_version && <span className="tag tag-forest">latest</span>}
                </td>
                <td>{label(v.strategy)}</td>
                <td>{v.summary || '—'}{v.notes && <div className="text-xs text-mute">Note: {v.notes}</div>}</td>
                <td className="num">{v.usage_count} {v.usage_count === 1 ? 'question' : 'questions'}</td>
                <td>{formatDateTime(v.created_at)}</td>
                <td>
                  <details>
                    <summary className="cursor-pointer text-sm">Show</summary>
                    {(v as PresetVersion & { admin_explanation?: string }).admin_explanation && (
                      <div className="mt-1">
                        <span className="tag tag-warning">Private: staff only</span>
                        <p className="pb-prose">{(v as PresetVersion & { admin_explanation?: string }).admin_explanation}</p>
                      </div>
                    )}
                    <pre className="ops-pre">{JSON.stringify(v.params, null, 2)}</pre>
                  </details>
                </td>
                <td>
                  <button type="button" className="btn btn-sm" onClick={() => onLoad(v)} aria-label={`Load version ${v.version} into the editor`}>
                    Load into editor
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
