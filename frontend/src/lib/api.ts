/**
 * Minimal JSON client for the Paperline API.
 *
 * - Same-origin requests with the session cookie (`credentials: 'same-origin'`).
 * - Unsafe methods echo Django's CSRF cookie in the `X-CSRFToken` header.
 * - Errors are thrown as `ApiError` carrying the backend's stable `code`
 *   (see docs/ARCHITECTURE.md §10), so callers can react to specific cases
 *   such as `stale_revision` or `session_superseded`.
 */

export interface ApiErrorBody {
  code: string;
  message: string;
  details?: unknown;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, body: ApiErrorBody) {
    super(body.message);
    this.name = 'ApiError';
    this.status = status;
    this.code = body.code;
    this.details = body.details;
  }

  /** True for failures where retrying later may succeed (offline, 5xx). */
  get isTransient(): boolean {
    return this.status === 0 || this.status >= 500;
  }
}

function readCookie(name: string): string | null {
  const match = document.cookie.split('; ').find((row) => row.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.split('=')[1]) : null;
}

let csrfPrimed = false;

/** Make sure the csrftoken cookie exists before the first unsafe request. */
export async function ensureCsrf(): Promise<void> {
  if (csrfPrimed && readCookie('csrftoken')) return;
  await fetch('/api/auth/csrf', { credentials: 'same-origin' });
  csrfPrimed = true;
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  /** Send multipart form data instead of JSON. */
  form?: FormData;
  /** Optional keepalive (used for telemetry sent while the page unloads). */
  keepalive?: boolean;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? 'GET';
  const headers: Record<string, string> = { Accept: 'application/json', ...options.headers };
  let body: BodyInit | undefined;

  if (method !== 'GET') {
    await ensureCsrf();
    const token = readCookie('csrftoken');
    if (token) headers['X-CSRFToken'] = token;
  }
  if (options.form) {
    body = options.form;
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(options.body);
  }

  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body,
      credentials: 'same-origin',
      signal: options.signal,
      keepalive: options.keepalive,
    });
  } catch (err) {
    if ((err as Error).name === 'AbortError') throw err;
    throw new ApiError(0, { code: 'network_error', message: 'Could not reach the server. Check your connection.' });
  }

  if (response.status === 204) return undefined as T;

  const isJson = response.headers.get('content-type')?.includes('application/json');
  const data = isJson ? await response.json().catch(() => null) : null;

  if (!response.ok) {
    const errorBody: ApiErrorBody = data?.error ?? {
      code: `http_${response.status}`,
      message: response.status >= 500 ? 'The server had a problem. Please try again.' : response.statusText,
    };
    throw new ApiError(response.status, errorBody);
  }
  return data as T;
}

export const api = {
  get: <T>(path: string, signal?: AbortSignal) => request<T>(path, { signal }),
  post: <T>(path: string, body?: unknown, headers?: Record<string, string>) =>
    request<T>(path, { method: 'POST', body: body ?? {}, headers }),
  put: <T>(path: string, body?: unknown, headers?: Record<string, string>) =>
    request<T>(path, { method: 'PUT', body, headers }),
  patch: <T>(path: string, body?: unknown) => request<T>(path, { method: 'PATCH', body }),
  del: <T>(path: string) => request<T>(path, { method: 'DELETE' }),
  upload: <T>(path: string, form: FormData) => request<T>(path, { method: 'POST', form }),
};

/** Human-readable message for any thrown value. */
export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return 'Something went wrong.';
}
