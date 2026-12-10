/**
 * Helpers shared by the end-to-end specs.
 *
 * Specs drive the real UI for the behaviour under test and use the API
 * (with the browser context's own session + CSRF cookie) only to *arrange*
 * scenarios quickly, e.g. creating an exam with a start time a few seconds
 * from now.
 */
import { expect, type APIRequestContext, type BrowserContext, type Page } from '@playwright/test';

export async function login(page: Page, username: string, password: string) {
  await page.goto('/login');
  await page.getByLabel('Username').fill(username);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page).not.toHaveURL(/\/login/);
}

async function csrfToken(context: BrowserContext): Promise<string> {
  const cookies = await context.cookies();
  return cookies.find((c) => c.name === 'csrftoken')?.value ?? '';
}

/** JSON API call using the page's signed-in session. Throws on non-2xx. */
export async function apiCall<T = unknown>(
  page: Page,
  method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  path: string,
  body?: unknown,
  headers: Record<string, string> = {},
): Promise<T> {
  const request: APIRequestContext = page.request;
  const token = await csrfToken(page.context());
  const response = await request.fetch(path, {
    method,
    data: body === undefined ? undefined : body,
    headers: { 'X-CSRFToken': token, Referer: page.url() || 'http://127.0.0.1:8012/', ...headers },
  });
  const text = await response.text();
  if (!response.ok()) throw new Error(`${method} ${path} → ${response.status()}: ${text.slice(0, 400)}`);
  return (text ? JSON.parse(text) : undefined) as T;
}

/** Fail the test if the page is wider than the viewport (horizontal overflow). */
export async function expectNoHorizontalOverflow(page: Page, label: string) {
  const { scrollWidth, innerWidth } = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(scrollWidth, `${label}: horizontal overflow (${scrollWidth} > ${innerWidth})`).toBeLessThanOrEqual(innerWidth);
}

export function uniqueName(prefix: string): string {
  return `${prefix} ${Date.now().toString(36)}`;
}

/** ISO string `seconds` from now (UTC). */
export function isoFromNow(seconds: number): string {
  return new Date(Date.now() + seconds * 1000).toISOString();
}

interface ExamRow {
  id: string;
  title: string;
}

/** Find an exam id by title prefix through the admin API. */
export async function adminExamId(page: Page, titlePrefix: string): Promise<string> {
  const data = await apiCall<{ results: ExamRow[] }>(page, 'GET', '/api/admin/exams');
  const exam = data.results.find((e) => e.title.startsWith(titlePrefix));
  if (!exam) throw new Error(`No exam starting with "${titlePrefix}"`);
  return exam.id;
}

/**
 * Create and publish a small exam through the admin API (used to arrange
 * timing scenarios). Returns the exam id.
 */
export async function createPublishedExam(
  page: Page,
  options: {
    title: string;
    template?: string;
    settings: Record<string, unknown>;
    sections?: { title: string; duration_seconds?: number; questions: number }[];
  },
): Promise<string> {
  const exam = await apiCall<{ id: string }>(page, 'POST', '/api/admin/exams', {
    title: options.title,
    template: options.template ?? 'custom',
  });
  const tree = await apiCall<{ sections: { id: string }[] }>(page, 'GET', `/api/admin/exams/${exam.id}/tree`);
  // Replace the template's sections with the requested structure.
  for (const s of tree.sections) await apiCall(page, 'DELETE', `/api/admin/exams/${exam.id}/nodes/${s.id}`);
  const sections = options.sections ?? [{ title: 'Section 1', questions: 2 }];
  let n = 0;
  for (const s of sections) {
    const created = await apiCall<{ created_id: string }>(page, 'POST', `/api/admin/exams/${exam.id}/nodes`, {
      kind: 'section',
      title: s.title,
      duration_seconds: s.duration_seconds ?? null,
    });
    for (let i = 0; i < s.questions; i++) {
      n += 1;
      await apiCall(page, 'POST', `/api/admin/exams/${exam.id}/questions`, {
        node_id: created.created_id,
        type: 'mcq',
        title: `E2E question ${n}`,
        content_md: `E2E question ${n}: which option is **Beta**?`,
        definition: { options: [{ id: 'a', content_md: 'Alpha' }, { id: 'b', content_md: 'Beta' }, { id: 'c', content_md: 'Gamma' }] },
        answer_key: { correct: ['b'] },
        solution_md: 'Beta is the intended answer (E2E-SOLUTION).',
        preset: 'mcq-4-1',
      });
    }
  }
  await apiCall(page, 'PATCH', `/api/admin/exams/${exam.id}`, options.settings);
  await apiCall(page, 'POST', `/api/admin/exams/${exam.id}/publish`);
  return exam.id;
}

/** Start an attempt as the signed-in student via the API; returns id + session token. */
export async function startAttempt(page: Page, examId: string): Promise<{ attemptId: string; token: string }> {
  const started = await apiCall<{ attempt_id: string; session_token: string }>(
    page,
    'POST',
    `/api/student/exams/${examId}/start`,
    { acknowledged: true },
  );
  return { attemptId: started.attempt_id, token: started.session_token };
}

/** Open the console for an attempt with its session token already stored (as the intro page does). */
export async function openConsole(page: Page, attemptId: string, token: string) {
  await page.addInitScript(
    ([id, t]) => window.sessionStorage.setItem(`paperline.session.${id}`, t),
    [attemptId, token] as const,
  );
  await page.goto(`/attempt/${attemptId}`);
  await expect(page.getByRole('button', { name: 'Submit test' })).toBeVisible();
}

/** Seconds shown by the console's main countdown ("Time left: 01:23 remaining"). */
export async function countdownSeconds(page: Page): Promise<number> {
  const label = (await page.getByRole('timer').first().getAttribute('aria-label')) ?? '';
  const match = /(\d+):(\d+)(?::(\d+))?/.exec(label);
  if (!match) throw new Error(`Unreadable countdown: ${label}`);
  const parts = match.slice(1).filter(Boolean).map(Number);
  return parts.length === 3 ? parts[0] * 3600 + parts[1] * 60 + parts[2] : parts[0] * 60 + parts[1];
}

/** Local-time value for an `<input type="datetime-local">` (browser and test run share the machine's timezone). */
export function localDateTimeInput(d: Date): string {
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

/**
 * Collects browser console errors and uncaught page errors so a spec can
 * assert the product ran without them. Expected failures (for example the
 * 403/404 a security test provokes on purpose) are filtered with `ignore`.
 */
export function collectConsoleErrors(page: Page, ignore: RegExp[] = []): string[] {
  const errors: string[] = [];
  const keep = (text: string) => !ignore.some((re) => re.test(text));
  page.on('console', (m) => {
    if (m.type() === 'error' && keep(m.text())) errors.push(`console: ${m.text()}`);
  });
  page.on('pageerror', (e) => {
    if (keep(e.message)) errors.push(`pageerror: ${e.message}`);
  });
  return errors;
}
