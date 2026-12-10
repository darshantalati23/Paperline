/** Builds one regrade adjustment: choose a question, then the kind-specific form. */
import { useEffect, useMemo, useState } from 'react';
import { Markdown } from '@/components/Markdown';
import { QUESTION_TYPE_LABELS, type QuestionType } from '@/lib/types';
import { useResource } from '@/lib/useResource';
import { gradingOpsApi } from '../client';
import type { Adjustment, AdjustmentKind, QuestionDetail } from '../types';
import { KIND_LABEL, type ExamQuestion } from './questions';

const KIND_HELP: Record<AdjustmentKind, string> = {
  replace_key: 'Use a different correct answer. Earlier accepted-answer and tolerance additions for this question are discarded.',
  accept_answers: 'Keep the existing key and also accept more answers.',
  numeric_tolerance: 'Exact and tolerance rules of the question become the tolerance below.',
  award_full: 'Give full marks, for example for a flawed question.',
  drop: 'Remove the question from every score and from the maximum.',
  marking_params: 'Change the marks for correct, incorrect or unanswered (applied on top of the question’s marking rule).',
  reset: 'Remove every override of this question and grade it by the published key again.',
};

function kindsFor(type: QuestionType): AdjustmentKind[] {
  const base: AdjustmentKind[] = ['replace_key'];
  if (['mcq', 'msq', 'text', 'numerical', 'multi_numerical'].includes(type)) base.push('accept_answers');
  if (type === 'numerical' || type === 'multi_numerical') base.push('numeric_tolerance');
  return [...base, 'award_full', 'drop', 'marking_params', 'reset'];
}

function Option({ o }: { o: { id: string; content_md: string } }) {
  return (
    <span className="ops-opt">
      <code className="ops-opt-id">{o.id}</code>
      <span className="ops-opt-body"><Markdown source={o.content_md} inline /></span>
    </span>
  );
}

function numberLines(text: string): { values: string[]; bad: string | null } {
  const values = text.split(/[\n,]+/).map((t) => t.trim()).filter(Boolean);
  const bad = values.find((v) => !Number.isFinite(Number(v)));
  return { values, bad: bad ?? null };
}

export function AdjustmentForm({ questions, onAdd }: { questions: ExamQuestion[]; onAdd: (a: Adjustment) => void }) {
  const [key, setKey] = useState('');
  const [kind, setKind] = useState<AdjustmentKind>('drop');
  const question = questions.find((q) => q.key === key) ?? null;
  const detail = useResource(() => gradingOpsApi.question(key), [key], { enabled: Boolean(key) });
  const d: QuestionDetail | null = key && detail.data?.id === key ? detail.data : null;
  const kinds = question ? kindsFor(question.type) : [];

  // Field state (reset whenever the question or kind changes).
  const [selected, setSelected] = useState<string[]>([]);
  const [extraSets, setExtraSets] = useState<string[][]>([[]]);
  const [bool, setBool] = useState<'true' | 'false'>('true');
  const [numValue, setNumValue] = useState('');
  const [numTol, setNumTol] = useState('');
  const [lines, setLines] = useState('');
  const [caseSensitive, setCaseSensitive] = useState(false);
  const [field, setField] = useState('');
  const [tolKind, setTolKind] = useState<'absolute' | 'relative'>('absolute');
  const [tolValue, setTolValue] = useState('');
  const [scope, setScope] = useState<'attempted' | 'all'>('attempted');
  const [correct, setCorrect] = useState('');
  const [incorrect, setIncorrect] = useState('');
  const [unanswered, setUnanswered] = useState('');
  const [json, setJson] = useState('');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setSelected([]); setExtraSets([[]]); setBool('true'); setNumValue(''); setNumTol(''); setLines(''); setCaseSensitive(false);
    setField(''); setTolKind('absolute'); setTolValue(''); setScope('attempted'); setCorrect(''); setIncorrect(''); setUnanswered(''); setError(null);
    setJson(d ? JSON.stringify(d.answer_key, null, 2) : '');
  }, [key, kind, d?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (question && !kinds.includes(kind)) setKind(kinds[0]);
  }, [question?.key]); // eslint-disable-line react-hooks/exhaustive-deps

  const options = useMemo(() => d?.definition.options ?? [], [d]);
  const fields = useMemo(() => ((d?.definition as { fields?: { id: string; label?: string }[] } | undefined)?.fields ?? []), [d]);
  const type = question?.type;
  const toggle = (id: string, single: boolean) => setSelected((prev) => (single ? [id] : prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  const build = (): Adjustment | string => {
    if (!question) return 'Choose a question.';
    const base = { kind, question_key: question.key } as const;
    switch (kind) {
      case 'drop': case 'reset': return { ...base };
      case 'award_full': return { ...base, scope };
      case 'numeric_tolerance': {
        const v = Number(tolValue);
        if (tolValue.trim() === '' || !Number.isFinite(v) || v < 0) return 'Enter a tolerance of zero or more.';
        const body: Adjustment = { ...base, [tolKind]: tolValue.trim() };
        if (type === 'multi_numerical') { if (!field) return 'Choose the field.'; body.field = field; }
        return body;
      }
      case 'marking_params': {
        const params: Record<string, string> = {};
        for (const [name, v] of [['correct', correct], ['incorrect', incorrect], ['unanswered', unanswered]] as const) {
          const t = v.trim();
          if (!t) continue;
          if (!Number.isFinite(Number(t))) return `“${name}” must be a number such as 4 or -1.`;
          params[name] = t;
        }
        if (Object.keys(params).length === 0) return 'Enter at least one marking parameter.';
        const merged = params;
        return { ...base, params: merged };
      }
      case 'replace_key': return buildKey(base);
      case 'accept_answers': return buildAccept(base);
    }
  };

  const buildKey = (base: { kind: AdjustmentKind; question_key: string }): Adjustment | string => {
    if (type === 'mcq') return selected.length === 1 ? { ...base, answer_key: { correct: selected } } : 'Choose the correct option.';
    if (type === 'msq') return selected.length > 0 ? { ...base, answer_key: { correct: selected } } : 'Choose at least one correct option.';
    if (type === 'true_false') return { ...base, answer_key: { correct: bool === 'true' } };
    if (type === 'numerical') {
      if (!Number.isFinite(Number(numValue)) || numValue.trim() === '') return 'Enter the correct value.';
      if (numTol.trim() !== '' && (!Number.isFinite(Number(numTol)) || Number(numTol) < 0)) return 'The tolerance must be zero or more.';
      const rule = numTol.trim() ? { type: 'tolerance', value: numValue.trim(), absolute: numTol.trim() } : { type: 'exact', value: numValue.trim() };
      return { ...base, answer_key: { accepted: [rule] } };
    }
    if (type === 'text') {
      const accepted = lines.split('\n').map((t) => t.trim()).filter(Boolean);
      return accepted.length ? { ...base, answer_key: { accepted, case_sensitive: caseSensitive, normalize_whitespace: true } } : 'Enter at least one accepted answer.';
    }
    try { return { ...base, answer_key: JSON.parse(json) }; } catch { return 'The answer key is not valid JSON.'; }
  };

  const buildAccept = (base: { kind: AdjustmentKind; question_key: string }): Adjustment | string => {
    if (type === 'mcq') return selected.length ? { ...base, values: selected } : 'Choose the options to accept.';
    if (type === 'msq') {
      const sets = extraSets.filter((s) => s.length > 0);
      return sets.length ? { ...base, values: sets } : 'Tick the options of at least one accepted combination.';
    }
    if (type === 'text') {
      const values = lines.split('\n').map((t) => t.trim()).filter(Boolean);
      return values.length ? { ...base, values } : 'Enter at least one answer.';
    }
    const { values, bad } = numberLines(lines);
    if (values.length === 0) return 'Enter at least one number.';
    if (bad) return `“${bad}” is not a number.`;
    if (type === 'multi_numerical') return field ? { ...base, field, values } : 'Choose the field.';
    return { ...base, values };
  };

  const add = () => {
    const r = build();
    if (typeof r === 'string') { setError(r); return; }
    setError(null);
    onAdd(r);
  };

  return (
    <div className="ops-adjust">
      <div className="ops-toolbar ops-toolbar-tight">
        <div className="field ops-grow">
          <label className="field-label" htmlFor="adj-q">Question</label>
          <select id="adj-q" className="select" value={key} onChange={(e) => setKey(e.target.value)}>
            <option value="">Choose a question…</option>
            {questions.map((q) => <option key={q.key} value={q.key}>Q{q.number}. {q.title} ({QUESTION_TYPE_LABELS[q.type]})</option>)}
          </select>
        </div>
        <div className="field">
          <label className="field-label" htmlFor="adj-kind">Adjustment</label>
          <select id="adj-kind" className="select" value={kind} disabled={!question} onChange={(e) => setKind(e.target.value as AdjustmentKind)}>
            {(question ? kinds : (Object.keys(KIND_LABEL) as AdjustmentKind[])).map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
          </select>
        </div>
      </div>

      {question && (
        <>
          <p className="ops-hint">{KIND_HELP[kind]}</p>
          {detail.loading && !d && <p className="text-sm text-soft">Loading the question…</p>}
          {detail.error && <div className="notice notice-danger mt-2" role="alert">{detail.error}</div>}

          {d && (kind === 'replace_key' || kind === 'accept_answers') && (type === 'mcq' || type === 'msq') && (
            <fieldset className="ops-radios mt-2">
              <legend className="field-label">
                {kind === 'replace_key' ? (type === 'mcq' ? 'Correct option' : 'Correct options') : type === 'mcq' ? 'Also accept these options' : 'Accepted combination (add several below)'}
              </legend>
              {type === 'msq' && kind === 'accept_answers' ? (
                <>
                  {extraSets.map((set, si) => (
                    <div key={si} className="ops-set">
                      <span className="text-xs text-mute">Combination {si + 1}</span>
                      {options.map((o) => (
                        <label key={o.id} className="ops-inline-check">
                          <input type="checkbox" checked={set.includes(o.id)} onChange={() => setExtraSets((prev) => prev.map((s, i) => (i === si ? (s.includes(o.id) ? s.filter((x) => x !== o.id) : [...s, o.id]) : s)))} />
                          <Option o={o} />
                        </label>
                      ))}
                    </div>
                  ))}
                  <button type="button" className="btn btn-sm" onClick={() => setExtraSets((p) => [...p, []])}>Add another combination</button>
                </>
              ) : (
                options.map((o) => (
                  <label key={o.id} className="ops-inline-check">
                    <input type={type === 'mcq' && kind === 'replace_key' ? 'radio' : 'checkbox'} name="adj-opt" checked={selected.includes(o.id)} onChange={() => toggle(o.id, type === 'mcq' && kind === 'replace_key')} />
                    <Option o={o} />
                  </label>
                ))
              )}
            </fieldset>
          )}

          {d && kind === 'replace_key' && type === 'true_false' && (
            <fieldset className="ops-radios mt-2">
              <legend className="field-label">Correct answer</legend>
              <label className="ops-inline-check"><input type="radio" name="adj-bool" checked={bool === 'true'} onChange={() => setBool('true')} /> True</label>
              <label className="ops-inline-check"><input type="radio" name="adj-bool" checked={bool === 'false'} onChange={() => setBool('false')} /> False</label>
            </fieldset>
          )}

          {d && kind === 'replace_key' && type === 'numerical' && (
            <div className="ops-row mt-2">
              <div className="field ops-narrow-lg"><label className="field-label" htmlFor="adj-nv">Correct value</label><input id="adj-nv" className="input tabular" inputMode="decimal" value={numValue} onChange={(e) => setNumValue(e.target.value)} /></div>
              <div className="field ops-narrow-lg"><label className="field-label" htmlFor="adj-nt">Absolute tolerance (optional)</label><input id="adj-nt" className="input tabular" inputMode="decimal" value={numTol} onChange={(e) => setNumTol(e.target.value)} placeholder="exact if empty" /></div>
            </div>
          )}

          {d && ((kind === 'replace_key' && type === 'text') || (kind === 'accept_answers' && (type === 'text' || type === 'numerical' || type === 'multi_numerical'))) && (
            <div className="mt-2">
              {kind === 'accept_answers' && type === 'multi_numerical' && (
                <div className="field ops-narrow-lg mb-2">
                  <label className="field-label" htmlFor="adj-field">Field</label>
                  <select id="adj-field" className="select" value={field} onChange={(e) => setField(e.target.value)}>
                    <option value="">Choose…</option>
                    {fields.map((f) => <option key={f.id} value={f.id}>{f.label ?? f.id}</option>)}
                  </select>
                </div>
              )}
              <div className="field">
                <label className="field-label" htmlFor="adj-lines">{type === 'text' ? 'Accepted answers (one per line)' : 'Values to accept (one per line)'}</label>
                <textarea id="adj-lines" className="textarea" rows={3} value={lines} onChange={(e) => setLines(e.target.value)} />
              </div>
              {type === 'text' && kind === 'replace_key' && (
                <label className="ops-inline-check mt-1"><input type="checkbox" checked={caseSensitive} onChange={(e) => setCaseSensitive(e.target.checked)} /> Case sensitive</label>
              )}
            </div>
          )}

          {d && kind === 'replace_key' && !['mcq', 'msq', 'true_false', 'numerical', 'text'].includes(type ?? '') && (
            <div className="field mt-2">
              <label className="field-label" htmlFor="adj-json">Answer key (JSON)</label>
              <textarea id="adj-json" className="textarea mono" rows={6} value={json} onChange={(e) => setJson(e.target.value)} spellCheck={false} />
              <span className="field-hint">Edited form of the question’s current key. The server validates it against the question and rejects an invalid key.</span>
            </div>
          )}

          {kind === 'numeric_tolerance' && (
            <div className="ops-row mt-2">
              {type === 'multi_numerical' && (
                <div className="field ops-narrow-lg">
                  <label className="field-label" htmlFor="adj-tf">Field</label>
                  <select id="adj-tf" className="select" value={field} onChange={(e) => setField(e.target.value)}>
                    <option value="">Choose…</option>
                    {fields.map((f) => <option key={f.id} value={f.id}>{f.label ?? f.id}</option>)}
                  </select>
                </div>
              )}
              <div className="field ops-narrow-lg">
                <label className="field-label" htmlFor="adj-tk">Tolerance type</label>
                <select id="adj-tk" className="select" value={tolKind} onChange={(e) => setTolKind(e.target.value as 'absolute' | 'relative')}>
                  <option value="absolute">Absolute (± value)</option>
                  <option value="relative">Relative (fraction, 0.01 = 1%)</option>
                </select>
              </div>
              <div className="field ops-narrow-lg"><label className="field-label" htmlFor="adj-tv">Tolerance</label><input id="adj-tv" className="input tabular" inputMode="decimal" value={tolValue} onChange={(e) => setTolValue(e.target.value)} /></div>
            </div>
          )}

          {kind === 'award_full' && (
            <fieldset className="ops-radios mt-2">
              <legend className="field-label">Who gets full marks</legend>
              <label className="ops-inline-check"><input type="radio" name="adj-scope" checked={scope === 'attempted'} onChange={() => setScope('attempted')} /> Everyone who attempted the question</label>
              <label className="ops-inline-check"><input type="radio" name="adj-scope" checked={scope === 'all'} onChange={() => setScope('all')} /> Everyone, including those who left it unanswered</label>
            </fieldset>
          )}

          {kind === 'marking_params' && (
            <div className="mt-2">
              <div className="ops-row">
                <div className="field ops-narrow"><label className="field-label" htmlFor="adj-mc">Correct</label><input id="adj-mc" className="input tabular" inputMode="decimal" value={correct} onChange={(e) => setCorrect(e.target.value)} placeholder="4" /></div>
                <div className="field ops-narrow"><label className="field-label" htmlFor="adj-mi">Incorrect</label><input id="adj-mi" className="input tabular" inputMode="decimal" value={incorrect} onChange={(e) => setIncorrect(e.target.value)} placeholder="-1" /></div>
                <div className="field ops-narrow"><label className="field-label" htmlFor="adj-mu">Unanswered</label><input id="adj-mu" className="input tabular" inputMode="decimal" value={unanswered} onChange={(e) => setUnanswered(e.target.value)} placeholder="0" /></div>
              </div>
              <p className="ops-hint">Leave a box empty to keep that value. These replace the matching marking parameters of this question only; the server rejects values the grading strategy does not accept.</p>
            </div>
          )}

          {d && (
            <details className="mt-2">
              <summary className="cursor-pointer text-sm">Current key in the question bank</summary>
              <pre className="ops-pre">{JSON.stringify(d.answer_key, null, 2)}</pre>
              <p className="ops-hint">Grading uses the key frozen in the published paper plus the overrides listed here; the bank copy may have changed since publishing.</p>
            </details>
          )}
        </>
      )}

      {error && <div className="notice notice-danger mt-2" role="alert">{error}</div>}
      <div className="mt-3">
        <button type="button" className="btn" disabled={!question || (kind !== 'drop' && kind !== 'reset' && kind !== 'award_full' && kind !== 'numeric_tolerance' && kind !== 'marking_params' && !d)} onClick={add}>Add to regrade</button>
      </div>
    </div>
  );
}
