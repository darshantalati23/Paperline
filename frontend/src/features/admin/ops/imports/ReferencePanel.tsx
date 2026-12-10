import { useState } from 'react';
import { Dialog } from '@/components/Dialog';
import { Markdown } from '@/components/Markdown';
import { ErrorNotice, Loading } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { importApi } from '../client';
import { CopyButton } from '../shared/bits';

function download(name: string, text: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

/** Sample archive, format specification and JSON Schemas. */
export function ReferencePanel() {
  const [spec, setSpec] = useState<string | null>(null);
  const [specOpen, setSpecOpen] = useState(false);
  const [schemas, setSchemas] = useState<Record<string, unknown> | null>(null);
  const [schemaName, setSchemaName] = useState('exam');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  const loadSpec = (open: boolean) => run(async () => {
    const text = spec ?? (await importApi.spec());
    setSpec(text);
    if (open) setSpecOpen(true);
    else download('paperline-zip-format.md', text, 'text/markdown');
  });
  const loadSchemas = () => run(async () => setSchemas((await importApi.schemas()).schemas));
  const schemaText = schemas ? JSON.stringify(schemas[schemaName], null, 2) : '';

  return (
    <section aria-labelledby="ref-title" className="ops-block">
      <h2 id="ref-title" className="text-lg">Format reference</h2>
      <p className="ops-hint">Everything an external author or AI tool needs to produce a valid archive.</p>
      <ul className="ops-linklist">
        <li>
          <a className="btn btn-sm" href={importApi.sampleUrl} download>Download sample ZIP</a>
          <span className="text-soft"> A small valid examination with images and grading presets.</span>
        </li>
        <li>
          <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void loadSpec(true)}>View specification</button>{' '}
          <button type="button" className="btn btn-sm btn-quiet" disabled={busy} onClick={() => void loadSpec(false)}>Download .md</button>
          <span className="text-soft"> Folder layout, files, fields and rules.</span>
        </li>
        <li>
          <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void loadSchemas()}>{schemas ? 'Reload JSON Schemas' : 'Show JSON Schemas'}</button>
          <span className="text-soft"> Machine-readable definitions of every JSON file.</span>
        </li>
      </ul>
      {error && <div className="mt-2"><ErrorNotice message={error} /></div>}
      {schemas && (
        <div className="mt-3">
          <div className="flex flex-wrap items-end gap-2">
            <div className="field">
              <label className="field-label" htmlFor="schema-name">Schema</label>
              <select id="schema-name" className="select" value={schemaName} onChange={(e) => setSchemaName(e.target.value)}>
                {Object.keys(schemas).map((k) => <option key={k} value={k}>{k}</option>)}
              </select>
            </div>
            <CopyButton text={schemaText} />
            <button type="button" className="btn btn-sm" onClick={() => download(`${schemaName}.schema.json`, schemaText, 'application/json')}>Download</button>
          </div>
          <pre className="ops-pre ops-pre-tall" tabIndex={0} aria-label={`${schemaName} JSON Schema`}>{schemaText}</pre>
        </div>
      )}
      <Dialog open={specOpen} onClose={() => setSpecOpen(false)} title="ZIP format specification" width={900}>
        {spec ? <Markdown source={spec} /> : <Loading />}
      </Dialog>
    </section>
  );
}
