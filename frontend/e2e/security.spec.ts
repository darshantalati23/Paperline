/**
 * Access control and answer-key secrecy, checked through the real UI and
 * with the signed-in browser sessions' own network traffic.
 */
import { expect, test, type Page, type Response } from '@playwright/test';
import { ADMIN, STUDENTS } from './env';
import { apiCall, createPublishedExam, isoFromNow, login, uniqueName } from './helpers';

const SECRET = 'E2E-SOLUTION';

/** Remember every response body the page receives so it can be searched afterwards. */
function recordBodies(page: Page) {
  const pending: Promise<{ url: string; status: number; body: string }>[] = [];
  page.on('response', (r: Response) => {
    pending.push(
      r
        .text()
        .then((body) => ({ url: r.url(), status: r.status(), body }))
        // Binary bodies (fonts) and aborted redirects carry no text to search.
        .catch(() => ({ url: r.url(), status: r.status(), body: '' })),
    );
  });
  return async () => Promise.all(pending);
}

test.describe('route and API protection', () => {
  test('a student cannot open any admin page and every admin API answers 403', async ({ browser }) => {
    const page = await (await browser.newContext()).newPage();
    await login(page, STUDENTS[0].username, STUDENTS[0].password);
    for (const path of ['/admin', '/admin/presets', '/admin/imports', '/admin/questions', '/admin/exams/00000000-0000-0000-0000-000000000000/build']) {
      await page.goto(path);
      await expect(page).not.toHaveURL(/\/admin/);
      await expect(page.getByRole('heading', { name: 'Examinations', level: 1 })).toBeVisible();
      // Nothing of the studio is rendered for a student.
      await expect(page.getByRole('navigation', { name: 'Administration' })).toHaveCount(0);
    }
    const id = '00000000-0000-0000-0000-000000000000';
    for (const path of [
      '/api/admin/exams',
      '/api/admin/questions',
      '/api/admin/grading/presets',
      '/api/admin/imports/jobs',
      `/api/admin/exams/${id}/monitor`,
      `/api/admin/exams/${id}/results`,
    ]) {
      const r = await page.request.get(path);
      expect(r.status(), `GET ${path}`).toBe(403);
    }
    // Unsafe methods are refused too (and never reach a handler).
    await expect(apiCall(page, 'POST', '/api/admin/exams', { title: 'x', template: 'custom' })).rejects.toThrow(/403/);
  });

  test('anonymous visitors are sent to the login page and APIs refuse them', async ({ browser }) => {
    const page = await (await browser.newContext()).newPage();
    for (const path of ['/exams', '/results', '/admin', '/admin/presets']) {
      await page.goto(path);
      await expect(page).toHaveURL(/\/login/);
      await expect(page.getByRole('heading', { name: 'Sign in', level: 1 })).toBeVisible();
    }
    for (const path of ['/api/student/exams', '/api/admin/exams', '/api/student/attempts/00000000-0000-0000-0000-000000000000']) {
      const r = await page.request.get(path);
      expect([401, 403], `GET ${path}`).toContain(r.status());
    }
  });

  test('after signing in the visitor lands where they were going', async ({ browser }) => {
    const page = await (await browser.newContext()).newPage();
    await page.goto('/results');
    await expect(page).toHaveURL(/\/login/);
    await page.getByLabel('Username').fill(STUDENTS[0].username);
    await page.getByLabel('Password', { exact: true }).fill(STUDENTS[0].password);
    await page.getByRole('button', { name: 'Sign in' }).click();
    await expect(page).toHaveURL(/\/results$/);
  });
});

test.describe.serial('answer-key secrecy and attempt isolation', () => {
  let examId = '';
  let attemptId = '';

  test('no solution or answer key reaches the student before release', async ({ browser }) => {
    const admin = await (await browser.newContext()).newPage();
    await login(admin, ADMIN.username, ADMIN.password);
    examId = await createPublishedExam(admin, {
      title: uniqueName('E2E secrecy'),
      settings: { timing_mode: 'individual', duration_seconds: 600, opens_at: isoFromNow(-60), latest_start_at: isoFromNow(3600) },
    });

    const student = await (await browser.newContext()).newPage();
    const bodies = recordBodies(student);
    await login(student, STUDENTS[0].username, STUDENTS[0].password);
    await student.goto(`/exams/${examId}`);
    await student.getByRole('checkbox', { name: /I have read these instructions/ }).check();
    await student.getByRole('button', { name: 'Start examination' }).click();
    await expect(student.getByRole('button', { name: 'Submit test' })).toBeVisible();
    attemptId = /attempt\/([0-9a-f-]+)/.exec(student.url())![1];

    // Work through the console: answer, mark, move on, and look at the page source on the way.
    await student.getByRole('radio', { name: /Beta/ }).check();
    await expect(student.getByText('Saved', { exact: true })).toBeVisible();
    expect(await student.content()).not.toContain(SECRET);
    await student.getByRole('button', { name: 'Save and go to next question' }).click();
    await expect(student.getByRole('heading', { name: 'Question 2', level: 2 })).toBeVisible();
    await student.getByRole('button', { name: 'Submit test' }).click();
    await student.getByRole('button', { name: 'Continue to submit' }).click();
    await student.getByRole('button', { name: 'Yes, submit final answers' }).click();
    await expect(student).toHaveURL(/\/receipt$/);
    expect(await student.content()).not.toContain(SECRET);

    // Before release the result and review pages say so, and the APIs refuse.
    await student.goto(`/results/${attemptId}`);
    await expect(student.getByText(/not been released|not released|will appear/i).first()).toBeVisible();
    expect(await student.content()).not.toContain(SECRET);
    expect((await student.request.get(`/api/student/attempts/${attemptId}/result`)).status()).toBe(403);
    expect((await student.request.get(`/api/student/attempts/${attemptId}/review`)).status()).toBe(403);
    await student.goto('/results');
    await student.goto('/exams');

    // The whole session's traffic: no solution text, no answer key field, no authoring-only field.
    const seen = await bodies();
    expect(seen.length).toBeGreaterThan(10);
    for (const r of seen) {
      expect(r.body, `solution text leaked in ${r.url}`).not.toContain(SECRET);
      if (r.url.includes('/api/student/')) {
        expect(r.body, `answer_key leaked in ${r.url}`).not.toContain('answer_key');
        expect(r.body, `solution_md leaked in ${r.url}`).not.toMatch(/"solution_md":\s*"[^"]/);
      }
    }
  });

  test("student B cannot load student A's attempt", async ({ browser }) => {
    expect(attemptId).not.toBe('');
    const rohan = await (await browser.newContext()).newPage();
    await login(rohan, STUDENTS[1].username, STUDENTS[1].password);
    for (const path of ['', '/clock', '/receipt', '/result', '/review']) {
      const r = await rohan.request.get(`/api/student/attempts/${attemptId}${path}`);
      expect(r.status(), `GET attempt${path}`).toBe(404);
    }
    // Writes with someone else's attempt id are refused as well.
    await expect(
      apiCall(rohan, 'POST', `/api/student/attempts/${attemptId}/submit`, {}, { 'X-Attempt-Session': 'not-a-real-token' }),
    ).rejects.toThrow(/404/);

    // The UI shows an error rather than anybody else's data.
    await rohan.goto(`/attempt/${attemptId}/receipt`);
    await expect(rohan.getByRole('alert').or(rohan.getByText(/could not|not found/i)).first()).toBeVisible();
    expect(await rohan.content()).not.toContain(SECRET);
    await rohan.goto(`/results/${attemptId}`);
    await expect(rohan.getByRole('alert').or(rohan.getByText(/could not|not found/i)).first()).toBeVisible();
    await expect(rohan.getByRole('heading', { name: /E2E secrecy/ })).toHaveCount(0);
  });
});
