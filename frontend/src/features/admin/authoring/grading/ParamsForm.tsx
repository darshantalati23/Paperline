/**
 * Per-question parameter overrides, derived from the strategy's JSON Schema.
 * Simple string/enum parameters get fields (the preset's value is the
 * placeholder); structured ones (weights, rule lists…) get an advanced JSON box.
 * Only keys that differ from the preset are stored in `params_override`.
 */
import { useEffect, useState } from 'react';
import type { SchemaProperty, StrategyInfo } from '../types';

type Override = Record<string, unknown> | null;

function isSimple(p: SchemaProperty): boolean {
  if (p.$ref) return false;
  if (p.type) return p.type === 'string';
  return Boolean(p.anyOf?.every((a) => a.type === 'string' || a.type === 'null'));
}

const pretty = (key: string) => key.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());

export function ParamsForm({
  strategy, base, override, onChange,
}: { strategy: StrategyInfo; base: Record<string, unknown>; override: Override; onChange: (o: Override) => void }) {
  const props = strategy.params_schema.properties ?? {};
  const simpleKeys = Object.keys(props).filter((k) => isSimple(props[k]));
  const complexKeys = Object.keys(props).filter((k) => !isSimple(props[k]));
  const current = override ?? {};

  const setKey = (key: string, value: unknown | undefined) => {
    const next = { ...current };
    if (value === undefined || value === '') delete next[key];
    else next[key] = value;
    onChange(Object.keys(next).length ? next : null);
  };

  const complexText = JSON.stringify(Object.fromEntries(complexKeys.filter((k) => k in current).map((k) => [k, current[k]])), null, 2);
  const [json, setJson] = useState(complexText === '{}' ? '' : complexText);
  const [jsonError, setJsonError] = useState<string | null>(null);
  useEffect(() => {
    setJson(complexText === '{}' ? '' : complexText);
    setJsonError(null);
    // Re-sync only when the question/strategy changes, not on every keystroke.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [strategy.key]);

  const applyJson = (text: string) => {
    setJson(text);
    try {
      const parsed = text.trim() ? JSON.parse(text) : {};
      if (typeof parsed !== 'object' || Array.isArray(parsed) || parsed === null) throw new Error('Must be a JSON object.');
      const next: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(current)) if (!complexKeys.includes(k)) next[k] = v;
      for (const [k, v] of Object.entries(parsed)) {
        if (!complexKeys.includes(k)) throw new Error(`"${k}" is not an advanced parameter of this preset.`);
        next[k] = v;
      }
      setJsonError(null);
      onChange(Object.keys(next).length ? next : null);
    } catch (e) {
      setJsonError((e as Error).message);
    }
  };

  return (
    <div className="grid gap-2">
      {simpleKeys.map((k) => {
        const p = props[k];
        const id = `param-${k}`;
        const baseValue = base[k] == null ? '' : String(base[k]);
        const overridden = k in current;
        return (
          <div key={k} className="field">
            <label className="field-label" htmlFor={id}>{p.title ?? pretty(k)}{overridden && <span className="ml-1 text-xs text-forest">(overridden)</span>}</label>
            {p.enum ? (
              <select id={id} className="select" value={String(current[k] ?? '')} onChange={(e) => setKey(k, e.target.value || undefined)}>
                <option value="">Preset: {baseValue || '—'}</option>
                {p.enum.map((v) => <option key={v} value={v}>{pretty(v)}</option>)}
              </select>
            ) : (
              <input id={id} className="input" value={String(current[k] ?? '')} placeholder={baseValue || 'not set'} onChange={(e) => setKey(k, e.target.value)} />
            )}
          </div>
        );
      })}
      {complexKeys.length > 0 && (
        <div className="field">
          <label className="field-label" htmlFor="param-json">Advanced parameters (JSON)</label>
          <textarea
            id="param-json"
            className="textarea mono"
            rows={5}
            value={json}
            aria-invalid={Boolean(jsonError) || undefined}
            placeholder={`Overrides for: ${complexKeys.join(', ')}. Empty uses the preset.`}
            onChange={(e) => applyJson(e.target.value)}
          />
          {jsonError ? <span className="field-error" role="alert">{jsonError}</span> : <span className="field-hint">Replaces the preset&rsquo;s value for each key listed.</span>}
        </div>
      )}
      {override && (
        <div><button type="button" className="btn btn-sm btn-quiet" onClick={() => { onChange(null); setJson(''); }}>Reset to preset values</button></div>
      )}
    </div>
  );
}
