/**
 * Staff-only explanation of the grading applied to the question being edited: the plain-language policy
 * (including the answer-dependent parts) and, for rule-like strategies, how many selections each rule decides.
 * Uses the admin dry-run endpoint with the real question as the sample; nothing is saved.
 */
import { useEffect, useState } from 'react';
import { request } from '@/lib/api';

export interface RuleStat { index: number; label: string; matches: number; fires: number; shadowed_by: number[] }
export interface ExplainResult {
  admin_explanation: string;
  rule_stats: { kind: string; total: number; items: RuleStat[]; default_fires: number; penalty_fires?: number } | null;
}

export interface ExplainInput {
  strategy: string;
  params: Record<string, unknown>;
  type: string;
  definition: Record<string, unknown>;
  answer_key: Record<string, unknown>;
}

export function useExplain(input: ExplainInput | null, delay = 700) {
  const [result, setResult] = useState<ExplainResult | null>(null);
  const key = input ? JSON.stringify(input) : '';
  useEffect(() => {
    if (!input) {
      setResult(null);
      return;
    }
    const controller = new AbortController();
    const t = window.setTimeout(() => {
      request<ExplainResult>('/api/admin/grading/validate', {
        method: 'POST',
        signal: controller.signal,
        body: {
          strategy: input.strategy,
          params: input.params,
          sample: { type: input.type, definition: input.definition, answer_key: input.answer_key },
        },
      }).then(
        (r) => setResult({ admin_explanation: r.admin_explanation, rule_stats: r.rule_stats }),
        () => undefined,
      );
    }, delay);
    return () => {
      window.clearTimeout(t);
      controller.abort();
    };
    // `key` captures every field of `input`.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, delay]);
  return result;
}
