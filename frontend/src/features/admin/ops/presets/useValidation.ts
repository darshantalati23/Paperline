import { useEffect, useMemo, useState } from 'react';
import { errorMessage } from '@/lib/api';
import { useDebounced } from '../shared/hooks';
import type { Params } from '../types';
import { checkPolicy } from './policyClient';
import type { PolicyCheck, PolicySample } from './policyTypes';

/**
 * Debounced server-side dry run. `settled` is false while the shown result belongs to older
 * inputs, which keeps Save disabled until the current policy has actually been validated.
 */
export function useValidation(strategy: string, params: Params, sample: PolicySample | null) {
  const key = useMemo(() => JSON.stringify([strategy, params, sample]), [strategy, params, sample]);
  const debounced = useDebounced(key, 450);
  const [state, setState] = useState<{ key: string; result: PolicyCheck | null; error: string | null } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const [s, p, sm] = JSON.parse(debounced) as [string, Params, PolicySample | null];
    checkPolicy(s, p, sm, controller.signal)
      .then((result) => setState({ key: debounced, result, error: null }))
      .catch((err) => {
        if ((err as Error).name !== 'AbortError') setState({ key: debounced, result: null, error: errorMessage(err) });
      });
    return () => controller.abort();
  }, [debounced]);

  const settled = state?.key === key;
  return { result: state?.result ?? null, error: settled ? state?.error ?? null : null, settled, stale: !settled };
}
