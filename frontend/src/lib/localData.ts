/**
 * Student-local attempt data hygiene.
 *
 * The exam console keeps per-attempt state (session tokens, queued answers,
 * drafts) in `localStorage` / `sessionStorage` under keys that start with
 * `paperline.`. That data belongs to one signed-in person: it must not survive
 * a sign-out or a different user signing in on the same browser.
 */

export const LOCAL_KEY_PREFIX = 'paperline.';
const SIGNED_IN_USER_KEY = 'paperline.auth.user';

function removePrefixed(store: Storage): void {
  const doomed: string[] = [];
  for (let i = 0; i < store.length; i += 1) {
    const key = store.key(i);
    if (key && key.startsWith(LOCAL_KEY_PREFIX)) doomed.push(key);
  }
  doomed.forEach((key) => store.removeItem(key));
}

/** Remove every `paperline.*` key from localStorage and sessionStorage. */
export function clearLocalAttemptData(): void {
  for (const getStore of [() => window.localStorage, () => window.sessionStorage]) {
    try {
      removePrefixed(getStore());
    } catch {
      /* storage unavailable (private mode / blocked): nothing to clear */
    }
  }
}

/**
 * Record which user this browser's local data belongs to. When it differs from
 * the previously recorded user (or the user signed out), local attempt data is
 * cleared first. Returns true when data was cleared.
 */
export function syncLocalDataOwner(userId: number | null): boolean {
  let previous: string | null = null;
  try {
    previous = window.localStorage.getItem(SIGNED_IN_USER_KEY);
  } catch {
    return false;
  }
  const next = userId === null ? null : String(userId);
  if (previous === next) return false;
  let cleared = false;
  if (previous !== null) {
    clearLocalAttemptData();
    cleared = true;
  }
  try {
    if (next !== null) window.localStorage.setItem(SIGNED_IN_USER_KEY, next);
  } catch {
    /* ignore */
  }
  return cleared;
}
