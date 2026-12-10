import type { Duplicate, PresetStatus } from '../types';
import { KEY_RE, type DupChoice, type Draft, type PresetChoice } from './commitModel';

const DUP_LABELS: Record<DupChoice, string> = {
  skip: 'Skip (do not import)',
  copy: 'Import as a copy',
  use_existing: 'Use the existing question',
};

/** One decision per imported question whose id already exists in the question bank. */
export function DuplicatesPanel({
  duplicates, draft, onChange,
}: {
  duplicates: Duplicate[];
  draft: Draft;
  onChange: (id: string, choice: DupChoice | undefined) => void;
}) {
  if (duplicates.length === 0) return null;
  const setAll = (choice: DupChoice) => {
    for (const d of duplicates) if (choice !== 'use_existing' || d.existing.same_type) onChange(d.question_id, choice);
  };
  return (
    <section aria-labelledby="dups-title" className="ops-block">
      <h2 id="dups-title" className="text-lg">Duplicate questions <span className="tag tag-warning">{duplicates.length}</span></h2>
      <p className="ops-hint">
        These question ids already exist in the question bank. Existing questions are never changed by an import; decide what happens
        to each imported one.
      </p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <span className="text-sm text-soft">Set all to:</span>
        {(['skip', 'copy', 'use_existing'] as DupChoice[]).map((c) => (
          <button key={c} type="button" className="btn btn-sm" onClick={() => setAll(c)}>{DUP_LABELS[c]}</button>
        ))}
      </div>
      <div className="table-wrap mt-2">
        <table className="table">
          <caption className="sr-only">Duplicate questions</caption>
          <thead>
            <tr>
              <th scope="col">Imported</th>
              <th scope="col">Already in the bank</th>
              <th scope="col">Decision</th>
            </tr>
          </thead>
          <tbody>
            {duplicates.map((d) => {
              const choice = draft.duplicates[d.question_id];
              return (
                <tr key={d.question_id}>
                  <td>
                    <div className="font-medium">{d.title}</div>
                    <div className="mono text-xs text-mute">{d.question_id} · {d.type}</div>
                  </td>
                  <td>
                    <div>{d.existing.title}</div>
                    <div className="text-xs text-mute">
                      revision {d.existing.revision} · {d.existing.type}
                      {d.existing.is_archived && ' · archived'}
                      {!d.existing.same_type && ' · different type'}
                    </div>
                  </td>
                  <td>
                    <select
                      className="select"
                      aria-label={`Decision for duplicate ${d.question_id}`}
                      aria-invalid={!choice || undefined}
                      value={choice ?? ''}
                      onChange={(e) => onChange(d.question_id, (e.target.value || undefined) as DupChoice | undefined)}
                    >
                      <option value="">Choose…</option>
                      {(Object.keys(DUP_LABELS) as DupChoice[]).map((c) => (
                        <option key={c} value={c} disabled={c === 'use_existing' && !d.existing.same_type}>
                          {DUP_LABELS[c]}{c === 'use_existing' && !d.existing.same_type ? ' (types differ)' : ''}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** Grading presets that differ from (or are missing in) the library must be resolved explicitly. */
export function PresetConflictsPanel({
  presets, draft, onChange,
}: {
  presets: PresetStatus[];
  draft: Draft;
  onChange: (ref: string, choice: PresetChoice | undefined) => void;
}) {
  if (presets.length === 0) return null;
  return (
    <section aria-labelledby="presets-title" className="ops-block">
      <h2 id="presets-title" className="text-lg">Grading preset conflicts <span className="tag tag-warning">{presets.length}</span></h2>
      <p className="ops-hint">
        The archive carries presets that clash with the library. A preset version in the library is never modified; either use
        the library version or import this one under a new key.
      </p>
      <ul className="ops-preset-list">
        {presets.map((p) => {
          const choice = draft.presets[p.ref];
          const canUse = p.status === 'conflict';
          const suggestion = `${p.ref.split('@')[0]}-imported`;
          return (
            <li key={p.ref}>
              <div className="flex flex-wrap items-baseline gap-2">
                <span className="mono font-medium">{p.ref}</span>
                <span>{p.name}</span>
                <span className="tag tag-warning">{canUse ? 'Differs from the library' : 'Version missing in the library'}</span>
              </div>
              <div className="ops-grid-2 mt-1">
                <details>
                  <summary className="text-sm cursor-pointer">Imported parameters ({p.strategy})</summary>
                  <pre className="ops-pre">{JSON.stringify(p.params, null, 2)}</pre>
                </details>
                {p.existing && (
                  <details>
                    <summary className="text-sm cursor-pointer">Library parameters</summary>
                    <pre className="ops-pre">{JSON.stringify(p.existing.params ?? p.existing, null, 2)}</pre>
                  </details>
                )}
              </div>
              <fieldset className="ops-radios mt-2">
                <legend className="sr-only">Resolution for {p.ref}</legend>
                <label>
                  <input
                    type="radio" name={`preset-${p.ref}`} disabled={!canUse}
                    checked={choice?.kind === 'use_existing'}
                    onChange={() => onChange(p.ref, { kind: 'use_existing' })}
                  />{' '}
                  Use the library preset {p.ref}{!canUse && ' (not available: that version does not exist)'}
                </label>
                <label>
                  <input
                    type="radio" name={`preset-${p.ref}`}
                    checked={choice?.kind === 'import_as'}
                    onChange={() => onChange(p.ref, { kind: 'import_as', key: choice?.kind === 'import_as' ? choice.key : suggestion })}
                  />{' '}
                  Import as a new preset
                </label>
                {choice?.kind === 'import_as' && (
                  <div className="field ml-6">
                    <label className="field-label" htmlFor={`key-${p.ref}`}>New preset key (becomes {choice.key || '…'}@1)</label>
                    <input
                      id={`key-${p.ref}`} className="input mono" value={choice.key}
                      aria-invalid={!KEY_RE.test(choice.key) || undefined}
                      onChange={(e) => onChange(p.ref, { kind: 'import_as', key: e.target.value.toLowerCase() })}
                    />
                    {!KEY_RE.test(choice.key) && <span className="field-error">Lowercase letters, digits, "-" and "_" only.</span>}
                  </div>
                )}
              </fieldset>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
