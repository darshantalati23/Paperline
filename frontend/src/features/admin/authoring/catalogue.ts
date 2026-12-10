/** Cached grading catalogue (strategies + presets) shared by every editor on the page. */
import { useEffect, useState } from 'react';
import { gradingApi } from './client';
import type { Preset, QuestionType, StrategyInfo } from './types';

export interface Catalogue {
  strategies: StrategyInfo[];
  presets: Preset[];
}

let cache: Catalogue | null = null;
let pending: Promise<Catalogue> | null = null;

export function loadCatalogue(): Promise<Catalogue> {
  if (cache) return Promise.resolve(cache);
  pending ??= Promise.all([gradingApi.strategies(), gradingApi.presets()])
    .then(([strategies, presets]) => (cache = { strategies, presets }))
    .finally(() => (pending = null));
  return pending;
}

/**
 * Forget the cached catalogue. Called whenever a preset is created, versioned
 * or archived (presets editor), so the paper builder - which lives in the same
 * single-page session - offers the new preset without a full page reload.
 */
export function invalidateCatalogue(): void {
  cache = null;
}

export function useCatalogue(): { catalogue: Catalogue | null; error: string | null } {
  const [catalogue, setCatalogue] = useState<Catalogue | null>(cache);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (cache) return;
    loadCatalogue().then(setCatalogue, (e: Error) => setError(e.message));
  }, []);
  return { catalogue, error };
}

/** Fallback when the exam's template names no preset for a type. */
const FALLBACK_PRESET: Record<QuestionType, string> = {
  mcq: 'mcq-4-1',
  msq: 'msq-jee-advanced',
  true_false: 'true-false-1',
  numerical: 'numerical-no-penalty',
  text: 'text-exact',
  matching: 'matching-per-pair',
  ordering: 'ordering-per-position',
  multi_numerical: 'multi-numeric-per-field',
};

/** Pin the newest version of the suggested preset (`key@version`), if it exists. */
export function suggestedPresetRef(
  type: QuestionType,
  templateSuggestions: Record<string, string>,
  catalogue: Catalogue | null,
): string | null {
  const key = templateSuggestions[type] ?? FALLBACK_PRESET[type];
  const preset = catalogue?.presets.find((p) => p.key === key && !p.archived);
  if (!preset || preset.latest_version == null) return catalogue ? null : key;
  return `${preset.key}@${preset.latest_version}`;
}
