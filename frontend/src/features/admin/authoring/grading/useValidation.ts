/** Debounced dry-run validation of the question as currently edited (nothing is saved). */
import { useEffect, useRef, useState } from 'react';
import { questionApi } from '../client';
import type { QuestionType, ValidationResult } from '../types';

export interface ValidationInput {
  type: QuestionType;
  content_md: string;
  definition: Record<string, unknown>;
  answer_key: Record<string, unknown>;
  solution_md: string;
  preset: string | null;
  params_override: Record<string, unknown> | null;
  group_id: string | null;
}

export function useValidation(input: ValidationInput | null, delay = 500) {
  const [result, setResult] = useState<ValidationResult | null>(null);
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(false);
  const seq = useRef(0);
  const key = input ? JSON.stringify(input) : '';

  useEffect(() => {
    if (!input) {
      setResult(null);
      return;
    }
    const mine = ++seq.current;
    setPending(true);
    const t = window.setTimeout(() => {
      questionApi.validate({ ...input }).then(
        (r) => {
          if (mine !== seq.current) return;
          setResult(r);
          setFailed(false);
          setPending(false);
        },
        () => {
          if (mine !== seq.current) return;
          setFailed(true);
          setPending(false);
        },
      );
    }, delay);
    return () => window.clearTimeout(t);
    // `key` captures every field of `input`.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, delay]);

  return { result, pending, failed };
}
