import { useMemo, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router';
import { AdminPage } from '@/app/layouts';
import { ErrorNotice, PageHeader, TextAreaField, TextField } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { QUESTION_TYPE_LABELS } from '@/lib/types';
import { gradingApi } from '../client';
import type { Params, Preset, PresetVersion, StrategyInfo } from '../types';
import './presets.css';
import type { PolicySample } from './policyTypes';
import { TemplatePicker } from './TemplatePicker';
import { ParamsForm } from './ParamsForm';
import { SamplePanel, defaultSample } from './SamplePanel';
import { ValidationPreview } from './ValidationPreview';
import { VersionHistory } from './VersionHistory';
import { useValidation } from './useValidation';

export interface Seed {
  strategy: string;
  params: Params;
  name: string;
  from: string;
}

const KEY_RE = /^[a-z0-9]+(?:[-_][a-z0-9]+)*$/;
const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v)) as T;

function sampleTypeFor(s: StrategyInfo | undefined): 'msq' | 'mcq' | null {
  if (!s) return null;
  if (s.types.includes('msq')) return 'msq';
  if (s.types.includes('mcq')) return 'mcq';
  return null;
}

export function EditorForm({ strategies, preset, seed, back }: { strategies: StrategyInfo[]; preset: Preset | null; seed: Seed | null; back: ReactNode }) {
  const navigate = useNavigate();
  const latest = preset?.versions.find((v) => v.version === preset.latest_version) ?? null;
  const initial = latest ?? seed;
  const firstStrategy = strategies.find((s) => s.key === 'fixed') ?? strategies[0];

  const [current, setCurrent] = useState<Preset | null>(preset);
  const [key, setKey] = useState('');
  const [name, setName] = useState(preset?.name ?? seed?.name ?? '');
  const [description, setDescription] = useState(preset?.description ?? '');
  const [notes, setNotes] = useState('');
  const [strategy, setStrategy] = useState(initial?.strategy ?? firstStrategy.key);
  const [params, setParams] = useState<Params>(() => clone(initial?.params ?? firstStrategy.defaults));
  const [sample, setSample] = useState<Record<string, PolicySample>>({});
  const [jsonText, setJsonText] = useState<string | null>(null);
  const [jsonError, setJsonError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const info = strategies.find((s) => s.key === strategy);
  const sampleType = sampleTypeFor(info);
  const activeSample = sampleType ? (sample[sampleType] ?? defaultSample(sampleType)) : null;
  const validation = useValidation(strategy, params, activeSample);
  const issues = validation.result?.issues ?? [];
  const errorCount = issues.filter((i) => i.level === 'error').length;

  const isNew = !current;
  const unchanged = useMemo(() => {
    const l = current?.versions.find((v) => v.version === current.latest_version);
    return Boolean(l) && l!.strategy === strategy && JSON.stringify(l!.params) === JSON.stringify(params);
  }, [current, strategy, params]);

  const keyProblem = isNew && key !== '' && !KEY_RE.test(key) ? 'Use lowercase letters, digits, "-" and "_" (for example my-msq-policy).' : null;
  const blockers: string[] = [];
  if (isNew && !key) blockers.push('Enter a key.');
  if (keyProblem) blockers.push('Fix the key.');
  if (isNew && !name.trim()) blockers.push('Enter a name.');
  if (!isNew && unchanged) blockers.push('No changes from the latest version.');
  if (current?.archived) blockers.push('The preset is archived; restore it to add versions.');
  if (jsonError) blockers.push('The advanced JSON has a syntax error.');
  if (validation.error) blockers.push('Validation could not run.');
  else if (!validation.result) blockers.push('Waiting for validation.');
  else if (validation.stale) blockers.push('Validating the latest change…');
  else if (errorCount > 0) blockers.push(`Fix ${errorCount} error${errorCount === 1 ? '' : 's'} listed under Checks.`);

  const changeStrategy = (next: string) => {
    const s = strategies.find((x) => x.key === next);
    if (!s) return;
    setStrategy(next);
    setParams(clone(s.defaults));
    setJsonText(null);
  };
  const loadVersion = (v: PresetVersion) => {
    setStrategy(v.strategy);
    setParams(clone(v.params));
    setJsonText(null);
    setNotice(`Loaded the parameters of version ${v.version}. Saving creates a new version; ${v.ref} itself is not changed.`);
    window.scrollTo({ top: 0 });
  };
  const applyTemplate = (p: Preset, v: PresetVersion) => {
    setStrategy(v.strategy);
    setParams(clone(v.params));
    setJsonText(null);
    if (!name.trim() || name.endsWith('(copy)')) setName(`${p.name} (copy)`);
    if (!description.trim()) setDescription(p.description);
    setNotice(`Loaded the policy of "${p.name}". Edit it below; saving creates a new, independent preset.`);
  };
  const applyJson = () => {
    try {
      const parsed = JSON.parse(jsonText ?? '');
      if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('The parameters must be a JSON object.');
      setParams(parsed as Params);
      setJsonError(null);
      setJsonText(null);
    } catch (e) {
      setJsonError(e instanceof Error ? e.message : 'Invalid JSON.');
    }
  };

  const save = async () => {
    setSaving(true);
    setSaveError(null);
    setNotice(null);
    try {
      if (isNew) {
        const created = await gradingApi.create({ key, name: name.trim(), description: description.trim(), strategy, params, notes: notes.trim() });
        navigate(`/admin/presets/${created.key}`, { replace: true });
      } else {
        const updated = await gradingApi.addVersion(current!.key, { strategy, params, notes: notes.trim() });
        setCurrent(updated);
        setNotes('');
        setNotice(`Version ${updated.latest_version} created. Earlier versions are unchanged.`);
      }
    } catch (err) {
      setSaveError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };
  const saveDetails = async () => {
    setSaving(true);
    setSaveError(null);
    try {
      setCurrent(await gradingApi.patch(current!.key, { name: name.trim(), description: description.trim() }));
      setNotice('Name and description saved.');
    } catch (err) {
      setSaveError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };
  const setArchived = async (archived: boolean) => {
    try {
      setCurrent(await gradingApi.patch(current!.key, { archived }));
    } catch (err) {
      setSaveError(errorMessage(err));
    }
  };

  const optionIds = activeSample?.options ?? [];
  const detailsChanged = !isNew && (name !== current!.name || description !== current!.description);

  return (
    <AdminPage wide>
      <PageHeader
        back={back}
        title={isNew ? 'New grading preset' : current!.name}
        description={
          isNew
            ? seed
              ? `Starting from ${seed.from}. Saving creates a new, independent preset at version 1.`
              : 'A preset is a named marking policy. Each save creates an immutable version.'
            : <><span className="mono">{current!.key}</span> · {current!.is_builtin ? 'built-in' : 'custom'} · latest version {current!.latest_version}</>
        }
      />
      {current?.archived && (
        <div className="notice notice-warning mb-3 flex flex-wrap items-center justify-between gap-2">
          <span>This preset is archived. It cannot receive new versions and is hidden from the question editor.</span>
          <button type="button" className="btn btn-sm" onClick={() => void setArchived(false)}>Restore preset</button>
        </div>
      )}
      {notice && <div className="notice notice-success mb-3" role="status">{notice}</div>}

      <div className="ops-editor">
        <div className="ops-editor-main">
          {isNew && !seed && <TemplatePicker strategies={strategies} onPick={applyTemplate} />}

          <section className="ops-block" aria-labelledby="ident-title">
            <h2 id="ident-title" className="text-lg">{isNew ? 'Identity' : 'Details'}</h2>
            <div className="ops-grid-2 mt-2">
              {isNew && (
                <TextField
                  label="Key"
                  hint="Permanent identifier used by questions and ZIP files, e.g. msq-my-policy."
                  value={key}
                  onChange={(e) => setKey(e.target.value.toLowerCase())}
                  error={keyProblem}
                  maxLength={64}
                  autoComplete="off"
                />
              )}
              <TextField label="Name" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />
            </div>
            <div className="mt-3">
              <TextAreaField label="Description (staff only)" value={description} onChange={(e) => setDescription(e.target.value)} maxLength={2000} rows={2} />
            </div>
            {detailsChanged && (
              <div className="mt-2">
                <button type="button" className="btn btn-sm" disabled={saving || !name.trim()} onClick={() => void saveDetails()}>
                  Save name and description
                </button>
                <span className="ops-hint ml-2">Renaming does not create a version.</span>
              </div>
            )}
          </section>

          <section className="ops-block" aria-labelledby="strategy-title">
            <h2 id="strategy-title" className="text-lg">Marking strategy</h2>
            <div className="field mt-2">
              <label className="field-label" htmlFor="strategy-select">Strategy</label>
              <select id="strategy-select" className="select" value={strategy} onChange={(e) => changeStrategy(e.target.value)}>
                {strategies.map((s) => (
                  <option key={s.key} value={s.key}>{s.label}</option>
                ))}
              </select>
            </div>
            {info && (
              <div className="mt-2 text-sm">
                <p className="text-soft">{info.description}</p>
                <p className="mt-1">
                  <span className="text-soft">Applies to: </span>
                  {info.types.map((t) => (
                    <span key={t} className="tag mr-1">{QUESTION_TYPE_LABELS[t]}</span>
                  ))}
                </p>
              </div>
            )}
            {!isNew && <p className="ops-hint mt-2">Changing the strategy or its parameters and saving creates version {(current!.latest_version ?? 0) + 1}.</p>}
          </section>

          <section className="ops-block" aria-labelledby="params-title">
            <h2 id="params-title" className="text-lg">Parameters</h2>
            <p className="ops-hint">Numbers may be written as 4, -1, 0.25 or 1/3. Marks are stored exactly, never as floating point.</p>
            {info && <ParamsForm schema={info.params_schema} params={params} onChange={(p) => { setParams(p); setJsonText(null); }} optionIds={optionIds} issues={issues} stats={validation.result?.rule_stats ?? null} />}
            <details className="ops-advanced mt-4" onToggle={(e) => { if (!(e.currentTarget as HTMLDetailsElement).open) { setJsonText(null); setJsonError(null); } }}>
              <summary>Advanced: JSON</summary>
              <p className="ops-hint mt-2">Edit the raw parameters. Nothing is executed; the backend validates the structure again on save.</p>
              <textarea
                className="textarea mono"
                rows={10}
                aria-label="Parameters as JSON"
                spellCheck={false}
                value={jsonText ?? JSON.stringify(params, null, 2)}
                onChange={(e) => { setJsonText(e.target.value); setJsonError(null); }}
              />
              {jsonError && <div className="field-error" role="alert">{jsonError}</div>}
              <div className="mt-2 flex gap-2">
                <button type="button" className="btn btn-sm" disabled={jsonText === null} onClick={applyJson}>Apply JSON</button>
                <button type="button" className="btn btn-sm btn-quiet" disabled={jsonText === null} onClick={() => { setJsonText(null); setJsonError(null); }}>Discard edits</button>
              </div>
            </details>
          </section>

          <section className="ops-block" aria-labelledby="save-title">
            <h2 id="save-title" className="text-lg">{isNew ? 'Save' : 'Save as a new version'}</h2>
            <div className="mt-2">
              <TextAreaField label="Version note (optional)" hint="Why this version exists; visible in the history." value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={2000} />
            </div>
            {saveError && <div className="mt-2"><ErrorNotice message={saveError} /></div>}
            <div className="mt-3 flex flex-wrap items-center gap-3">
              <button type="button" className="btn btn-primary" disabled={blockers.length > 0 || saving} onClick={() => void save()}>
                {saving ? 'Saving…' : isNew ? 'Create preset (version 1)' : `Create version ${(current!.latest_version ?? 0) + 1}`}
              </button>
              {current && !current.archived && (
                <button type="button" className="btn btn-quiet" onClick={() => void setArchived(true)}>Archive preset</button>
              )}
            </div>
            {blockers.length > 0 && (
              <ul className="ops-blockers" aria-label="Why saving is disabled">
                {blockers.map((b) => <li key={b}>{b}</li>)}
              </ul>
            )}
          </section>
        </div>

        <aside className="ops-editor-side" aria-label="Preview">
          {activeSample ? (
            <SamplePanel sample={activeSample} onChange={(s) => setSample((all) => ({ ...all, [s.type]: s }))} />
          ) : (
            <section className="ops-block">
              <h3>Sample question</h3>
              <p className="ops-hint">This strategy marks matching, ordering or multi-field answers; no option sample is needed.</p>
            </section>
          )}
          <ValidationPreview result={validation.result} error={validation.error} stale={validation.stale} />
        </aside>
      </div>

      {current && <VersionHistory preset={current} strategies={strategies} onLoad={loadVersion} />}
    </AdminPage>
  );
}
