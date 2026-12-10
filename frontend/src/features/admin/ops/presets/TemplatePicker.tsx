import { useMemo, useState } from 'react';
import { ErrorNotice, Loading } from '@/components/ui';
import { QUESTION_TYPE_LABELS, type QuestionType } from '@/lib/types';
import { useResource } from '@/lib/useResource';
import { gradingApi } from '../client';
import type { Preset, PresetVersion, StrategyInfo } from '../types';

/** One-line example for the template list: the description when it has one, else the student-facing summary. */
function example(p: Preset, v: PresetVersion): string {
  return p.description || v.summary;
}

/**
 * "Start from a template": every active preset is a template. Choosing one copies its strategy and
 * parameters into the editor; the new preset stays independent of the template it came from.
 */
export function TemplatePicker({ strategies, onPick }: { strategies: StrategyInfo[]; onPick: (preset: Preset, version: PresetVersion) => void }) {
  const presets = useResource(() => gradingApi.presets(), []);
  const [type, setType] = useState<QuestionType | ''>('');
  const [picked, setPicked] = useState<string | null>(null);

  const rows = useMemo(() => {
    return (presets.data ?? [])
      .filter((p) => !p.archived)
      .map((p) => ({ preset: p, version: p.versions.find((v) => v.version === p.latest_version) ?? p.versions[p.versions.length - 1] }))
      .filter((r) => r.version && (!type || strategies.find((s) => s.key === r.version.strategy)?.types.includes(type)));
  }, [presets.data, type, strategies]);

  const types = Object.keys(QUESTION_TYPE_LABELS) as QuestionType[];
  return (
    <section className="ops-block" aria-labelledby="template-title">
      <h2 id="template-title" className="text-lg">Start from a template</h2>
      <p className="ops-hint">Pick a ready-made policy to adapt, or skip this and choose a strategy below. The template itself is never changed.</p>
      <div className="field mt-2 pb-template-filter">
        <label className="field-label" htmlFor="template-type">Question type</label>
        <select id="template-type" className="select" value={type} onChange={(e) => setType(e.target.value as QuestionType | '')}>
          <option value="">All types</option>
          {types.map((t) => <option key={t} value={t}>{QUESTION_TYPE_LABELS[t]}</option>)}
        </select>
      </div>
      {presets.loading && !presets.data ? (
        <Loading />
      ) : presets.error ? (
        <ErrorNotice message={presets.error} onRetry={() => void presets.reload()} />
      ) : (
        <ul className="pb-templates" aria-label="Templates">
          {rows.map(({ preset, version }) => (
            <li key={preset.key} className={picked === preset.key ? 'is-picked' : ''}>
              <div className="pb-template-main">
                <strong>{preset.name}</strong>
                <span className="mono text-xs text-mute"> {preset.key}</span>
                <div className="text-sm text-soft">{example(preset, version)}</div>
                <div className="text-xs text-mute">{strategies.find((s) => s.key === version.strategy)?.label ?? version.strategy}</div>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                aria-label={`Use template ${preset.name}`}
                onClick={() => {
                  setPicked(preset.key);
                  onPick(preset, version);
                }}
              >
                {picked === preset.key ? 'Selected' : 'Use'}
              </button>
            </li>
          ))}
          {rows.length === 0 && <li className="ops-hint">No templates for this type.</li>}
        </ul>
      )}
    </section>
  );
}
