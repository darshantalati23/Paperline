import { request } from '@/lib/api';
import type { Params } from '../types';
import type { PolicyCheck, PolicySample } from './policyTypes';

/** Dry run of a policy against a sample question, including selection limits. */
export function checkPolicy(strategy: string, params: Params, sample: PolicySample | null, signal?: AbortSignal) {
  const definition = sample
    ? {
        options: sample.options.map((id) => ({ id, content_md: id.toUpperCase() })),
        ...(sample.min_selections ? { min_selections: sample.min_selections } : {}),
        ...(sample.max_selections ? { max_selections: sample.max_selections } : {}),
      }
    : undefined;
  return request<PolicyCheck>('/api/admin/grading/validate', {
    method: 'POST',
    signal,
    body: {
      strategy,
      params,
      ...(sample ? { sample: { type: sample.type, definition, answer_key: { correct: sample.correct } } } : {}),
    },
  });
}
