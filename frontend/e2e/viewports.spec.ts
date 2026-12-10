/**
 * Visual and structural pass over every screen at three viewport sizes:
 * desktop 1440x900, tablet 820x1180 and phone 390x844.
 *
 * For each screen: no horizontal page overflow, no browser console errors or
 * uncaught exceptions, and a full-page screenshot in
 * `test-results/screens/<page>-<width>.png` for visual review.
 * Overflow and console problems are collected softly so one run lists every
 * affected screen instead of stopping at the first.
 */
import fs from 'node:fs';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { ADMIN, STUDENTS } from './env';
import { adminExamId, apiCall, collectConsoleErrors, login } from './helpers';

const SIZES = [
  { name: 'desktop', width: 1440, height: 900 },
  { name: 'tablet', width: 820, height: 1180 },
  { name: 'phone', width: 390, height: 844 },
] as const;
const SHOTS = 'test-results/screens';

/** Wait until spinners/skeletons are gone, then check overflow and save the screenshot. */
async function capture(page: Page, name: string, width: number) {
  await expect(page.locator('[aria-busy="true"], .spinner')).toHaveCount(0, { timeout: 15_000 });
  await page.waitForTimeout(300); // let fonts/layout settle
  const { scrollWidth, innerWidth } = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect.soft(scrollWidth, `${name}@${width}: horizontal overflow (${scrollWidth} > ${innerWidth})`).toBeLessThanOrEqual(innerWidth);
  await page.screenshot({ path: `${SHOTS}/${name}-${width}.png`, fullPage: true });
}

async function open(page: Page, path: string, ready: () => Promise<unknown>) {
  await page.goto(path);
  await ready();
}

for (const size of SIZES) {
  test(`every screen at ${size.width}x${size.height} (${size.name})`, async ({ browser }) => {
    fs.mkdirSync(SHOTS, { recursive: true });
    const viewport = { width: size.width, height: size.height };
    const w = size.width;
    const contexts: BrowserContext[] = [];
    const newPage = async () => {
      const ctx = await browser.newContext({ viewport });
      contexts.push(ctx);
      return ctx.newPage();
    };
    const watch = (p: Page) => collectConsoleErrors(p);

    // ---------------------------------------------------------------- anonymous
    const anon = await newPage();
    const anonErrors = watch(anon);
    await open(anon, '/login', () => expect(anon.getByRole('heading', { name: 'Sign in' })).toBeVisible());
    await capture(anon, 'login', w);

    // ---------------------------------------------------------------- arrange (admin API, not under test)
    const admin = await newPage();
    const adminErrors = watch(admin);
    await login(admin, ADMIN.username, ADMIN.password);
    const foundations = await adminExamId(admin, 'Foundations of Mechanics');
    const releasedId = await adminExamId(admin, 'Motion and forces');
    const copy = await apiCall<{ id: string; title: string }>(admin, 'POST', `/api/admin/exams/${foundations}/duplicate`);
    await apiCall(admin, 'POST', `/api/admin/exams/${copy.id}/publish`);

    // ---------------------------------------------------------------- student
    const student = await newPage();
    const studentErrors = watch(student);
    await login(student, STUDENTS[0].username, STUDENTS[0].password);
    await expect(student.getByRole('heading', { name: 'Examinations', level: 1 })).toBeVisible();
    await capture(student, 'catalogue', w);

    await open(student, `/exams/${copy.id}`, () => expect(student.getByRole('heading', { name: copy.title, level: 1 })).toBeVisible());
    await capture(student, 'instructions', w);
    await student.getByRole('checkbox', { name: /I have read these instructions/ }).check();
    await student.getByRole('button', { name: 'Start examination' }).click();
    await expect(student.getByRole('button', { name: 'Submit test' })).toBeVisible();
    const attemptId = /attempt\/([0-9a-f-]+)/.exec(student.url())![1];
    await capture(student, 'console', w);

    // Palette: always visible on desktop, a drawer behind the header button on smaller screens.
    const paletteToggle = student.getByRole('button', { name: 'Question palette' });
    if (size.name !== 'desktop') {
      await paletteToggle.click();
      await expect(student.getByRole('complementary', { name: /Question palette/ })).toBeVisible();
      await capture(student, 'console-palette', w);
      await student.keyboard.press('Escape');
      if (await student.getByRole('complementary', { name: /Question palette/ }).isVisible()) await paletteToggle.click();
    } else {
      await capture(student, 'console-palette', w);
    }

    // A matching question (the widest control) via the palette's "All sections".
    const allSections = student.getByRole('button', { name: 'All sections' });
    if (size.name !== 'desktop') await paletteToggle.click();
    if (await allSections.isVisible()) await allSections.click();
    await student.getByRole('button', { name: /^Question 8:/ }).click();
    if (size.name !== 'desktop' && (await student.getByRole('complementary', { name: /Question palette/ }).isVisible())) {
      await student.keyboard.press('Escape');
    }
    await expect(student.getByRole('heading', { name: 'Question 8', level: 2 })).toBeVisible();
    await capture(student, 'console-matching', w);

    await student.getByRole('button', { name: 'Submit test' }).click();
    await expect(student.getByRole('dialog', { name: 'Submit test — summary' })).toBeVisible();
    await capture(student, 'console-submit-dialog', w);
    await student.getByRole('button', { name: 'Continue to submit' }).click();
    await student.getByRole('button', { name: 'Yes, submit final answers' }).click();
    await expect(student).toHaveURL(/\/receipt$/);
    await expect(student.getByText('Receipt code', { exact: true })).toBeVisible();
    await capture(student, 'receipt', w);

    const myResults = await apiCall<{ results: { attempt_id: string; exam_id: string }[] }>(student, 'GET', '/api/student/results');
    const releasedAttempt = myResults.results.find((r) => r.exam_id === releasedId)!.attempt_id;
    await open(student, '/results', () => expect(student.getByRole('heading', { name: /Results/, level: 1 })).toBeVisible());
    await capture(student, 'results-list', w);
    await open(student, `/results/${releasedAttempt}`, () => expect(student.locator('.stu-score-value')).toBeVisible());
    await capture(student, 'result', w);
    await open(student, `/results/${releasedAttempt}/review`, () => expect(student.getByText(/Showing \d+ of \d+ questions/)).toBeVisible());
    await capture(student, 'review', w);

    // ---------------------------------------------------------------- admin
    await open(admin, '/admin', () => expect(admin.getByRole('heading', { name: 'Examinations', level: 1 })).toBeVisible());
    await expect(admin.getByRole('table', { name: 'Examinations' })).toBeVisible();
    await capture(admin, 'admin-exams', w);

    const tree = await apiCall<{ sections: { items: { question: { id: string } }[] }[] }>(admin, 'GET', `/api/admin/exams/${copy.id}/tree`);
    const firstQuestion = tree.sections[0].items[0].question.id;
    await open(admin, `/admin/exams/${copy.id}/build?q=${firstQuestion}`, () => expect(admin.getByRole('main', { name: 'Question editor' }).getByRole('heading', { name: /^Question 1/ })).toBeVisible());
    await capture(admin, 'builder', w);
    await open(admin, `/admin/exams/${copy.id}/settings`, () => expect(admin.getByRole('group', { name: 'Timing' })).toBeVisible());
    await capture(admin, 'settings', w);
    await open(admin, `/admin/exams/${copy.id}/summary`, () => expect(admin.getByRole('heading', { name: 'Totals' })).toBeVisible());
    await capture(admin, 'summary', w);
    await open(admin, '/admin/questions', () => expect(admin.getByRole('heading', { name: 'Question bank', level: 1 })).toBeVisible());
    await capture(admin, 'question-bank', w);
    await open(admin, '/admin/presets', () => expect(admin.getByRole('heading', { name: 'Grading presets', level: 1 })).toBeVisible());
    await expect(admin.getByRole('table', { name: 'Grading presets' })).toBeVisible();
    await capture(admin, 'presets', w);
    await open(admin, '/admin/presets/msq-jee-advanced', () => expect(admin.getByRole('heading', { name: 'Scoring truth table' })).toBeVisible());
    await capture(admin, 'preset-editor', w);
    await open(admin, '/admin/imports', () => expect(admin.getByRole('heading', { name: 'Import examinations', level: 1 })).toBeVisible());
    await capture(admin, 'imports', w);
    await open(admin, `/admin/exams/${copy.id}/monitor`, () => expect(admin.locator('dl[aria-label="Attempt counts"]')).toBeVisible());
    await expect(admin.getByRole('table', { name: 'Attempts' })).toBeVisible();
    await capture(admin, 'monitor', w);
    await open(admin, `/admin/exams/${releasedId}/results`, () => expect(admin.getByRole('table', { name: 'Results per student' })).toBeVisible());
    await capture(admin, 'results', w);

    // ---------------------------------------------------------------- console health
    const all = [...anonErrors, ...studentErrors, ...adminErrors];
    expect.soft(all, `browser console errors at ${w}px`).toEqual([]);
    for (const c of contexts) await c.close();
  });
}
