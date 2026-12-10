/**
 * Right pane, grading half: preset (filtered by question type), optional
 * per-question parameter overrides, live bounds + student-facing marking
 * summary, and the MSQ scoring table.
 *
 * Changes to the preset/parameters are *staged*: the panel previews the
 * resulting marks and truth table, and only "Apply grading" writes them to
 * the question (which then autosaves). This keeps an author from silently
 * changing how an existing question is scored.
 */
import { useEffect, useMemo, useState } from 'react';
import { formatScore } from '@/lib/format';
import { Loading } from '@/components/ui';
import { useCatalogue } from '../catalogue';
import type { Preset, PresetVersion } from '../types';
import type { QuestionDraft } from '../useQuestionDraft';
import { IssueList, TruthTable } from './Issues';
import { ParamsForm } from './ParamsForm';
import { useExplain } from './useExplain';
import { useValidation } from './useValidation';

type Override = Record<string, unknown> | null;
interface Stage { preset: string | null; params: Override }

function findVersion(presets: Preset[], ref: string | null): { preset: Preset; version: PresetVersion } | null {
  if (!ref) return null;
  const [key, ver] = ref.split('@');
  const preset = presets.find((p) => p.key === key);
  const version = preset?.versions.find((v) => (ver ? v.version === Number(ver) : v.version === preset.latest_version));
  return preset && version ? { preset, version } : null;
}

export function GradingPanel({ draft }: { draft: QuestionDraft }) {
  const { catalogue, error } = useCatalogue();
  const { question, fields, update } = draft;
  const [stage, setStage] = useState<Stage | null>(null);
  useEffect(() => setStage(null), [question?.id]);

  const committed: Stage | null = fields ? { preset: fields.preset, params: fields.params_override } : null;
  const effective = stage ?? committed;

  const validation = useValidation(
    question && fields && effective
      ? {
          type: question.type, content_md: fields.content_md, definition: fields.definition,
          answer_key: fields.answer_key, solution_md: fields.solution_md,
          preset: effective.preset, params_override: effective.params, group_id: fields.group_id,
        }
      : null,
  );

  const explainPreset = effective ? findVersion(catalogue?.presets ?? [], effective.preset) : null;
  const explain = useExplain(
    question && fields && explainPreset
      ? {
          strategy: explainPreset.version.strategy,
          params: { ...explainPreset.version.params, ...(effective?.params ?? {}) },
          type: question.type,
          definition: fields.definition,
          answer_key: fields.answer_key,
        }
      : null,
  );

  const grouped = useMemo(() => {
    if (!catalogue || !question) return [];
    return catalogue.strategies
      .filter((s) => s.types.includes(question.type))
      .map((s) => ({
        strategy: s,
        presets: catalogue.presets.filter(
          (p) => !p.archived && p.latest_version != null && p.versions.find((v) => v.version === p.latest_version)?.strategy === s.key,
        ),
      }))
      .filter((g) => g.presets.length);
  }, [catalogue, question]);

  if (error) return <p className="notice notice-danger">{error}</p>;
  if (!question || !fields || !committed || !effective) return null;
  if (!catalogue) return <Loading label="Loading grading presets…" />;

  const current = findVersion(catalogue.presets, effective.preset);
  const strategy = current ? catalogue.strategies.find((s) => s.key === current.version.strategy) : undefined;
  const latestRef = current ? `${current.preset.key}@${current.preset.latest_version}` : null;
  const outdated = current && latestRef !== effective.preset;
  const differs = stage != null && (stage.preset !== committed.preset || JSON.stringify(stage.params) !== JSON.stringify(committed.params));
  const listed = grouped.some((g) => g.presets.some((p) => `${p.key}@${p.latest_version}` === effective.preset));

  const choosePreset = (ref: string) => {
    const next: Stage = { preset: ref || null, params: null };
    // First choice on a question with no grading yet applies straight away.
    if (!committed.preset) {
      update({ preset: next.preset, params_override: null });
      setStage(null);
    } else setStage(next);
  };
  const changeParams = (params: Override) => {
    const next = { preset: effective.preset, params };
    if (!committed.preset) update({ params_override: params });
    else setStage(next);
  };
  const result = validation.result;
  const bounds = result?.grading;

  return (
    <div className="grid gap-3">
      <div className="field">
        <label className="field-label" htmlFor="preset-select">Grading preset</label>
        <select id="preset-select" className="select" value={effective.preset ?? ''} onChange={(e) => choosePreset(e.target.value)}>
          <option value="">Choose a preset…</option>
          {!listed && effective.preset && <option value={effective.preset}>{current?.preset.name ?? effective.preset} (v{current?.version.version}, older)</option>}
          {grouped.map(({ strategy: s, presets }) => (
            <optgroup key={s.key} label={s.label}>
              {presets.map((p) => <option key={p.key} value={`${p.key}@${p.latest_version}`}>{p.name}</option>)}
            </optgroup>
          ))}
        </select>
        <span className="field-hint">Only presets that apply to this question type are listed.</span>
      </div>

      {outdated && !stage && (
        <p className="notice notice-info">
          This question uses version {current.version.version}; version {current.preset.latest_version} exists.{' '}
          <button type="button" className="underline text-forest" onClick={() => setStage({ preset: latestRef, params: committed.params })}>Preview the newer version</button>
        </p>
      )}
      {current && <p className="text-xs text-soft">{current.preset.description}</p>}

      {strategy && current && (
        <details className="rounded-[5px] border border-line bg-white" open={Boolean(effective.params)}>
          <summary className="cursor-pointer px-3 py-1.5 text-sm font-medium">
            Override parameters for this question {effective.params && <span className="font-normal text-forest">· {Object.keys(effective.params).length} changed</span>}
          </summary>
          <div className="border-t border-line p-3">
            <ParamsForm strategy={strategy} base={current.version.params} override={effective.params} onChange={changeParams} />
          </div>
        </details>
      )}

      <section aria-label="Marking" className="rounded-[5px] border border-line bg-white p-3">
        <h3 className="au-section-title">Marking {stage && <span className="font-normal text-warning">· preview</span>}</h3>
        {bounds ? (
          <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-sm">
            <dt className="text-soft">Maximum</dt><dd className="tabular">{formatScore(bounds.max_score)}</dd>
            <dt className="text-soft">Minimum</dt><dd className="tabular">{formatScore(bounds.min_score)}</dd>
            <dt className="text-soft">Students see <span className="tag tag-success">public</span></dt><dd>{bounds.marking_summary}</dd>
          </dl>
        ) : (
          <p className="mt-1 text-sm text-mute">{validation.pending ? 'Checking…' : 'Marks appear once the question has no errors.'}</p>
        )}
      </section>

      {explain?.admin_explanation && (
        <section aria-label="How this question is marked" className="rounded-[5px] border border-line border-l-[3px] border-l-warning bg-white p-3">
          <h3 className="au-section-title">
            How this question is marked <span className="tag tag-warning">private: staff only</span>
          </h3>
          <p className="mt-1 whitespace-pre-line text-sm" data-testid="question-admin-explanation">{explain.admin_explanation}</p>
          {explain.rule_stats && explain.rule_stats.items.length > 0 && (
            <details className="mt-2">
              <summary className="cursor-pointer text-sm font-medium">Which rules decide the score ({explain.rule_stats.total} possible selections)</summary>
              <ul className="mt-1 grid gap-0.5 text-sm" aria-label="Rule precedence">
                {explain.rule_stats.items.map((it) => (
                  <li key={it.index} className={it.fires === 0 ? 'text-warning' : ''}>
                    {it.index + 1}. {it.label}: decides {it.fires} of {explain.rule_stats!.total}
                    {it.fires === 0 && (it.matches > 0 ? ` (every selection it matches is decided by earlier rule ${it.shadowed_by.map((j) => j + 1).join(', ')})` : ' (never matches)')}
                  </li>
                ))}
                <li className="text-soft">Default: decides {explain.rule_stats.default_fires} of {explain.rule_stats.total}</li>
              </ul>
            </details>
          )}
          <p className="mt-1 text-xs text-mute">Students never receive this text; they see only the marking line above.</p>
        </section>
      )}

      {differs && (
        <div className="notice notice-warning grid gap-2" role="group" aria-label="Pending grading change">
          <p>Grading change not applied yet. Review the marks{question.type === 'msq' ? ' and scoring table' : ''} below.</p>
          <div className="flex gap-2">
            <button type="button" className="btn btn-sm btn-primary" onClick={() => { update({ preset: stage!.preset, params_override: stage!.params }); setStage(null); }}>
              Apply grading
            </button>
            <button type="button" className="btn btn-sm" onClick={() => setStage(null)}>Discard</button>
          </div>
        </div>
      )}

      {result?.truth_table && (
        <section aria-label="Scoring table">
          <h3 className="au-section-title mb-1">How every selection scores</h3>
          <TruthTable rows={result.truth_table.rows} exhaustive={result.truth_table.exhaustive} />
        </section>
      )}

      <section aria-label="Problems">
        <h3 className="au-section-title mb-1">Checks</h3>
        {validation.failed && <p className="notice notice-warning">Could not run checks. They will retry on your next edit.</p>}
        {result && <IssueList issues={result.issues} empty="No problems found." />}
      </section>
    </div>
  );
}
