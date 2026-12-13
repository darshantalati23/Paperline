/**
 * Helpers shared by the end-to-end specs.
 *
 * Specs drive the real UI for the behaviour under test and use the API
 * (with the browser context's own session + CSRF cookie) only to *arrange*
 * scenarios quickly, e.g. creating an exam with a start time a few seconds
 * from now.
 */
import { inflateRawSync } from 'node:zlib';
import { expect, type APIRequestContext, type Browser, type BrowserContext, type Page } from '@playwright/test';

export async function login(page: Page, email: string, password: string) {
  await page.goto('/login');
  await page.getByLabel('Email').fill(email);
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

/* ------------------------------------------------------------------ V2 helpers */

export interface QuestionSpec {
  /** Defaults to a three-option single choice question whose right answer is option B ("Beta"). */
  type?: 'mcq' | 'msq' | 'numerical' | 'true_false' | 'text';
  title?: string;
  content_md?: string;
  definition?: Record<string, unknown>;
  answer_key?: Record<string, unknown>;
  preset?: string;
  solution_md?: string;
  /** Per question marking key, e.g. `mcq-4-1`. */
  topics?: string[];
}

export interface SectionSpec {
  title: string;
  duration_seconds?: number | null;
  /** Node policies (`SectionNode.settings`): shuffle, navigation, response_limit, pool, ... */
  settings?: Record<string, unknown>;
  /** A number of default MCQs, or explicit specs. */
  questions: number | QuestionSpec[];
  subsections?: { title: string; settings?: Record<string, unknown>; questions: number | QuestionSpec[] }[];
}

export interface BuiltExam {
  id: string;
  sections: { id: string; title: string; questionIds: string[]; subsections: { id: string; questionIds: string[] }[] }[];
  questionIds: string[];
}

const DEFAULT_MCQ = {
  type: 'mcq' as const,
  definition: { options: [{ id: 'a', content_md: 'Alpha' }, { id: 'b', content_md: 'Beta' }, { id: 'c', content_md: 'Gamma' }] },
  answer_key: { correct: ['b'] },
  preset: 'mcq-4-1',
};

/**
 * Create an exam (drafts only touched through the admin API), optionally publish it. Every question
 * text starts with `<title> Q<n>` so specs can find it in the console.
 */
export async function buildExam(
  admin: Page,
  options: {
    title: string;
    settings?: Record<string, unknown>;
    sections: SectionSpec[];
    publish?: boolean;
  },
): Promise<BuiltExam> {
  const exam = await apiCall<{ id: string }>(admin, 'POST', '/api/admin/exams', { title: options.title, template: 'custom' });
  const tree = await apiCall<{ sections: { id: string }[] }>(admin, 'GET', `/api/admin/exams/${exam.id}/tree`);
  for (const s of tree.sections) await apiCall(admin, 'DELETE', `/api/admin/exams/${exam.id}/nodes/${s.id}`);
  const built: BuiltExam = { id: exam.id, sections: [], questionIds: [] };
  let n = 0;
  const addQuestions = async (nodeId: string, spec: number | QuestionSpec[]): Promise<string[]> => {
    const specs: QuestionSpec[] = typeof spec === 'number' ? Array.from({ length: spec }, () => ({})) : spec;
    const ids: string[] = [];
    for (const q of specs) {
      n += 1;
      const created = await apiCall<{ id?: string; question?: { id: string } }>(admin, 'POST', `/api/admin/exams/${exam.id}/questions`, {
        node_id: nodeId,
        ...DEFAULT_MCQ,
        title: q.title ?? `${options.title} Q${n}`,
        content_md: q.content_md ?? `${options.title} Q${n}: which option is **Beta**?`,
        solution_md: q.solution_md ?? 'Beta is the intended answer (E2E-SOLUTION).',
        ...q,
      });
      ids.push((created.id ?? created.question?.id)!);
    }
    return ids;
  };
  for (const s of options.sections) {
    const node = await apiCall<{ created_id: string }>(admin, 'POST', `/api/admin/exams/${exam.id}/nodes`, {
      kind: 'section',
      title: s.title,
      duration_seconds: s.duration_seconds ?? null,
      ...(s.settings ? { settings: s.settings } : {}),
    });
    const section = { id: node.created_id, title: s.title, questionIds: await addQuestions(node.created_id, s.questions), subsections: [] as { id: string; questionIds: string[] }[] };
    for (const sub of s.subsections ?? []) {
      const created = await apiCall<{ created_id: string }>(admin, 'POST', `/api/admin/exams/${exam.id}/nodes`, {
        kind: 'subsection',
        parent_id: node.created_id,
        title: sub.title,
        ...(sub.settings ? { settings: sub.settings } : {}),
      });
      section.subsections.push({ id: created.created_id, questionIds: await addQuestions(created.created_id, sub.questions) });
    }
    built.sections.push(section);
    built.questionIds.push(...section.questionIds, ...section.subsections.flatMap((x) => x.questionIds));
  }
  const settings = { timing_mode: 'individual', duration_seconds: 1800, opens_at: isoFromNow(-3600), latest_start_at: isoFromNow(86400), ...(options.settings ?? {}) };
  await apiCall(admin, 'PATCH', `/api/admin/exams/${exam.id}`, settings);
  if (options.publish !== false) await apiCall(admin, 'POST', `/api/admin/exams/${exam.id}/publish`);
  return built;
}

/** A signed-in browser page for a student created through the public registration endpoint. */
export async function registerStudent(browser: Browser, tag: string): Promise<{ page: Page; email: string }> {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  const email = `e2e.${tag}.${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}@paperline.test`;
  const csrf = await context.request.get('/api/auth/csrf');
  expect(csrf.ok()).toBeTruthy();
  const token = (await context.cookies()).find((c) => c.name === 'csrftoken')?.value ?? '';
  const res = await context.request.post('/api/auth/register', {
    data: { email, password: 'Qa-Strong-Pass-7391', display_name: `E2E ${tag}` },
    headers: { 'X-CSRFToken': token, Referer: 'http://127.0.0.1:8012/' },
  });
  expect(res.status(), await res.text()).toBe(201);
  return { page, email };
}

/** Raw attempt write as the student (answer a question). `payload: undefined` leaves the answer unchanged. */
export async function writeAnswer(
  page: Page,
  attemptId: string,
  token: string,
  key: string,
  body: { payload?: unknown; marked_for_review?: boolean; base_revision?: number; op_id?: string },
) {
  return apiCall<{ revision: number }>(
    page,
    'PUT',
    `/api/student/attempts/${attemptId}/responses/${key}`,
    { base_revision: 0, op_id: `e2e-${Math.random().toString(36).slice(2)}`, ...body },
    { 'X-Attempt-Session': token },
  );
}

export async function submitAttemptApi(page: Page, attemptId: string, token: string) {
  return apiCall(page, 'POST', `/api/student/attempts/${attemptId}/submit`, {}, { 'X-Attempt-Session': token });
}

/** Status code and error code of a failing API call made through `apiCall` (message is `METHOD path → status: body`). */
export function errorCodeOf(err: unknown): { status: number; code: string } {
  const text = String((err as Error)?.message ?? err);
  const status = Number(/→ (\d+):/.exec(text)?.[1] ?? 0);
  const code = /"code":\s*"([a-z_]+)"/.exec(text)?.[1] ?? '';
  return { status, code };
}

/** Expect an API call to be refused with the given status and (optionally) error code. */
export async function expectApiError(promise: Promise<unknown>, status: number, code?: string) {
  let caught: unknown = null;
  try {
    await promise;
  } catch (e) {
    caught = e;
  }
  expect(caught, 'the call should have been refused').not.toBeNull();
  const got = errorCodeOf(caught);
  expect(got.status, String((caught as Error).message)).toBe(status);
  if (code) expect(got.code, String((caught as Error).message)).toBe(code);
}

/** New browser context signed in as the administrator. */
export async function adminPage(browser: Browser, viewport = { width: 1440, height: 900 }): Promise<Page> {
  const page = await (await browser.newContext({ viewport })).newPage();
  await login(page, 'admin@paperline.com', 'abc@1234');
  return page;
}

/** New browser context signed in as the given account. */
export async function userPage(browser: Browser, email: string, password = 'abc@1234', viewport = { width: 1440, height: 900 }): Promise<Page> {
  const page = await (await browser.newContext({ viewport })).newPage();
  await login(page, email, password);
  return page;
}

/** Palette button of a question by its number (opens the all-sections view first when needed). */
export function paletteButton(page: Page, number: number) {
  return page.getByRole('button', { name: new RegExp(`^Question ${number}:`) });
}

/** Entries of a ZIP archive (names and bytes) - enough to prove an export is a readable archive. */
export function readZip(buffer: Buffer): Map<string, Buffer> {
  const out = new Map<string, Buffer>();
  let eocd = -1;
  for (let i = buffer.length - 22; i >= 0; i--) {
    if (buffer.readUInt32LE(i) === 0x06054b50) {
      eocd = i;
      break;
    }
  }
  if (eocd < 0) throw new Error('not a ZIP archive: no end-of-central-directory record');
  const count = buffer.readUInt16LE(eocd + 10);
  let pos = buffer.readUInt32LE(eocd + 16);
  for (let n = 0; n < count; n++) {
    if (buffer.readUInt32LE(pos) !== 0x02014b50) throw new Error('corrupt central directory');
    const method = buffer.readUInt16LE(pos + 10);
    const compressed = buffer.readUInt32LE(pos + 20);
    const nameLen = buffer.readUInt16LE(pos + 28);
    const extraLen = buffer.readUInt16LE(pos + 30);
    const commentLen = buffer.readUInt16LE(pos + 32);
    const localOffset = buffer.readUInt32LE(pos + 42);
    const name = buffer.subarray(pos + 46, pos + 46 + nameLen).toString('utf8');
    const start = localOffset + 30 + buffer.readUInt16LE(localOffset + 26) + buffer.readUInt16LE(localOffset + 28);
    const raw = buffer.subarray(start, start + compressed);
    out.set(name, method === 0 ? Buffer.from(raw) : inflateRawSync(raw));
    pos += 46 + nameLen + extraLen + commentLen;
  }
  return out;
}
