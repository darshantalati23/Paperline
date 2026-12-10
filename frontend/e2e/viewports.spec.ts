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
import { fileURLToPath } from 'node:url';
import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { ADMIN, STUDENTS } from './env';
import {
  adminExamId,
  adminPage,
  apiCall,
  buildExam,
  collectConsoleErrors,
  login,
  registerStudent,
  startAttempt,
  submitAttemptApi,
  uniqueName,
  userPage,
  writeAnswer,
  type BuiltExam,
} from './helpers';

const SIZES = [
  { name: 'desktop', width: 1440, height: 900 },
  { name: 'tablet', width: 820, height: 1180 },
  { name: 'phone', width: 390, height: 844 },
] as const;
const SHOTS = 'test-results/screens';
const SAMPLE_ZIP = fileURLToPath(new URL('../../docs/samples/paperline-sample-exam.zip', import.meta.url));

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
    await login(admin, ADMIN.email, ADMIN.password);
    const foundations = await adminExamId(admin, 'Foundations of Mechanics');
    const releasedId = await adminExamId(admin, 'Motion and forces');
    const copy = await apiCall<{ id: string; title: string }>(admin, 'POST', `/api/admin/exams/${foundations}/duplicate`);
    await apiCall(admin, 'POST', `/api/admin/exams/${copy.id}/publish`);

    // ---------------------------------------------------------------- student
    const student = await newPage();
    const studentErrors = watch(student);
    await login(student, STUDENTS[0].email, STUDENTS[0].password);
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
    await open(admin, `/admin/exams/${copy.id}/monitor`, () => expect(admin.locator('dl[aria-label^="Attempt counts"]')).toBeVisible());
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

// ======================================================================================================
// V2 screens: result tabs, history, notebook, practice, grading, analytics, monitor, settings, bank,
// imports, builder with policies and bulk selection, console choice screen.
// ======================================================================================================

interface V2Data {
  resultsExam: BuiltExam;
  attemptOfA: string;
  policyExam: BuiltExam;
  practiceId: number;
  duplicateId: string;
}
let v2: V2Data;
const extraStudents: { page: Page; email: string }[] = [];

test.describe.serial('V2 screens', () => {
  test.beforeAll(async ({ browser }) => {
    test.setTimeout(300_000); // arranges data for every V2 screen
    fs.mkdirSync(SHOTS, { recursive: true });
    const admin = await adminPage(browser);
    const questions = [
      {},
      {},
      {},
      { type: 'true_false' as const, title: 'Moons item (true/false)', content_md: 'The Earth has exactly one natural satellite.', definition: {}, answer_key: { correct: true }, preset: 'true-false-1', topics: ['astronomy'] },
      { type: 'numerical' as const, title: 'Gravity item (numerical)', content_md: 'Give g in m/s^2.', definition: { integer_only: false }, answer_key: { accepted: [{ type: 'exact', value: '9.8' }] }, preset: 'numerical-no-penalty', topics: ['mechanics'] },
    ];
    const resultsExam = await buildExam(admin, {
      title: uniqueName('VP results'),
      settings: { policies: { attempts: { max_attempts: 2, ranking: 'highest', cooldown_minutes: 0 } } },
      sections: [{ title: 'Mixed', questions }],
    });
    const take = async (page: Page, k: number) => {
      const { attemptId, token } = await startAttempt(page, resultsExam.id);
      for (let i = 0; i < 3; i++) await writeAnswer(page, attemptId, token, resultsExam.questionIds[i], { payload: { selected: i < k ? 'b' : 'a' } });
      await writeAnswer(page, attemptId, token, resultsExam.questionIds[3], { payload: { value: k >= 2 } });
      if (k >= 3) await writeAnswer(page, attemptId, token, resultsExam.questionIds[4], { payload: { value: '9.8' } });
      await submitAttemptApi(page, attemptId, token);
      return attemptId;
    };
    const a = await userPage(browser, STUDENTS[0].email);
    const b = await userPage(browser, STUDENTS[1].email);
    const c = await userPage(browser, STUDENTS[2].email);
    const attemptOfA = await take(a, 0);
    await take(b, 3);
    await take(c, 2);
    for (const [i, k] of [1, 2, 3].entries()) {
      const extra = await registerStudent(browser, `vp${i}`);
      extraStudents.push(extra);
      await take(extra.page, k);
    }
    await apiCall(admin, 'POST', `/api/admin/exams/${resultsExam.id}/close`);
    await apiCall(admin, 'POST', `/api/admin/exams/${resultsExam.id}/release`, {
      mode: 'manual',
      flags: { scores: true, breakdown: true, responses: true, answers: true, solutions: true, ranks: true, cohort: true },
    });
    // The notebook needs collected mistakes and a practice session to look at.
    await apiCall(a, 'POST', '/api/student/learning/notebook/sync');
    const entries = await apiCall<{ results: { id: number; exam: { id: string } }[] }>(a, 'GET', '/api/student/learning/notebook');
    const ids = entries.results.filter((e) => e.exam.id === resultsExam.id).map((e) => e.id);
    expect(ids.length).toBeGreaterThan(0);
    const practice = await apiCall<{ id: number }>(a, 'POST', '/api/student/learning/practice', { entry_ids: ids, count: 4 });

    // A paper with node policies for the builder screens (a draft: pool, answer limit, per-question timer).
    const policyExam = await buildExam(admin, {
      title: uniqueName('VP policies'),
      sections: [
        { title: 'Pooled part', questions: 4, settings: { pool: { draw: 2 }, shuffle: true } },
        { title: 'Choose any two', questions: 4, settings: { response_limit: { count: 2, mode: 'limit' }, question_timer_seconds: 90, read_only_revisit: true } },
      ],
      publish: false,
    });
    const foundations = await adminExamId(admin, 'Foundations of Mechanics');
    const copy = await apiCall<{ id: string }>(admin, 'POST', `/api/admin/exams/${foundations}/duplicate`);
    v2 = { resultsExam, attemptOfA, policyExam, practiceId: practice.id, duplicateId: copy.id };
    await admin.context().close();
    for (const p of [a, b, c]) await p.context().close();
  });
  test.afterAll(async () => {
    for (const x of extraStudents) await x.page.context().close();
  });

  for (const size of SIZES) {
    test(`V2 screens at ${size.width}x${size.height} (${size.name})`, async ({ browser }) => {
      test.setTimeout(240_000);
      const viewport = { width: size.width, height: size.height };
      const w = size.width;
      const contexts: BrowserContext[] = [];
      const newPage = async () => {
        const ctx = await browser.newContext({ viewport });
        contexts.push(ctx);
        return ctx.newPage();
      };
      const as = async (email: string) => {
        const p = await newPage();
        const errors = collectConsoleErrors(p);
        await login(p, email, email.startsWith('admin') ? ADMIN.password : STUDENTS[0].password);
        return { p, errors };
      };
      const { resultsExam, attemptOfA, policyExam, practiceId, duplicateId } = v2;

      // ------------------------------------------------------------------------------ student
      const { p: student, errors: studentErrors } = await as(STUDENTS[0].email);
      const tab = (suffix: string) => `/results/${attemptOfA}${suffix}`;
      await open(student, tab(''), () => expect(student.locator('.stu-score-value')).toBeVisible());
      await expect(student.getByRole('heading', { name: 'Accuracy and partial credit' })).toBeVisible();
      await capture(student, 'v2-result-overview', w);
      await open(student, tab('/time'), () => expect(student.getByRole('heading', { name: 'Time data coverage' })).toBeVisible());
      await expect(student.getByRole('heading', { name: 'Viewing time per question' })).toBeVisible();
      await capture(student, 'v2-result-time', w);
      await open(student, tab('/sections'), () => expect(student.getByRole('heading', { name: 'Sections and subsections' })).toBeVisible());
      await capture(student, 'v2-result-sections', w);
      await open(student, tab('/compare'), () => expect(student.getByRole('heading', { name: 'Your place in the cohort' })).toBeVisible());
      await capture(student, 'v2-result-compare', w);
      await open(student, tab('/solutions'), () => expect(student.getByText(/Showing \d+ of \d+ questions/)).toBeVisible());
      await capture(student, 'v2-result-solutions', w);
      await open(student, '/results', () => expect(student.getByRole('table', { name: 'My attempts' })).toBeVisible());
      await capture(student, 'v2-results-list', w);
      await open(student, '/history', () => expect(student.getByRole('heading', { name: 'Performance history', level: 1 })).toBeVisible());
      await capture(student, 'v2-history', w);
      await open(student, '/learning', () => expect(student.getByRole('heading', { name: 'Mistake notebook', level: 1 })).toBeVisible());
      await expect(student.getByRole('region', { name: 'Notebook entries' }).getByRole('listitem').first()).toBeVisible();
      await student.getByRole('region', { name: 'Notebook entries' }).getByRole('button', { expanded: false }).first().click();
      await capture(student, 'v2-notebook', w);
      await open(student, '/learning/practice', () => expect(student.getByRole('heading', { name: 'Start a new session' })).toBeVisible());
      await capture(student, 'v2-practice-list', w);
      await open(student, `/learning/practice/${practiceId}`, () => expect(student.getByRole('article', { name: /^Question 1$/ })).toBeVisible());
      await capture(student, 'v2-practice-session', w);

      // Console: optional sections (the choice screen), on a fresh attempt.
      const admin = await as(ADMIN.email);
      const choice = await buildExam(admin.p, {
        title: uniqueName('VP choice'),
        sections: [{ title: 'Core', questions: 1 }, { title: 'Option X', questions: 2 }, { title: 'Option Y', questions: 2 }],
        publish: false,
      });
      await apiCall(admin.p, 'PATCH', `/api/admin/exams/${choice.id}`, { policies: { section_choice: { choose: 1, section_ids: choice.sections.slice(1).map((s) => s.id) }, question_timer_seconds: 120 } });
      await apiCall(admin.p, 'POST', `/api/admin/exams/${choice.id}/publish`);
      const taker = await as(STUDENTS[1].email);
      const started = await startAttempt(taker.p, choice.id);
      await taker.p.addInitScript(([id, t]) => window.sessionStorage.setItem(`paperline.session.${id}`, t), [started.attemptId, started.token] as const);
      await open(taker.p, `/attempt/${started.attemptId}`, () => expect(taker.p.getByRole('heading', { name: 'Choose your sections' })).toBeVisible());
      await capture(taker.p, 'v2-console-choice', w);
      await taker.p.getByRole('radio', { name: /Option X/ }).check();
      await taker.p.getByRole('button', { name: 'Choose 1 section' }).click();
      await expect(taker.p.getByRole('dialog', { name: 'Confirm your sections' })).toBeVisible();
      await capture(taker.p, 'v2-console-choice-confirm', w);
      await taker.p.getByRole('button', { name: 'Confirm — this is final' }).click();
      await expect(taker.p.getByRole('button', { name: 'Submit test' })).toBeVisible();
      await expect(taker.p.getByRole('timer', { name: /Time left for this question/ })).toBeVisible();
      await capture(taker.p, 'v2-console-question-timer', w);

      // ------------------------------------------------------------------------------ administrator
      const a = admin.p;
      await open(a, `/admin/exams/${choice.id}/monitor`, () => expect(a.getByRole('table', { name: 'Attempts' })).toBeVisible());
      await expect(a.getByRole('row', { name: /Student B/ })).toBeVisible();
      await capture(a, 'v2-monitor', w);
      await a.getByRole('button', { name: 'Pause Student B' }).click();
      await expect(a.getByRole('dialog', { name: 'Pause Student B' })).toBeVisible();
      await capture(a, 'v2-monitor-pause-dialog', w);
      await a.keyboard.press('Escape');
      await a.getByRole('button', { name: 'Adjust deadline of Student B' }).click();
      await expect(a.getByRole('dialog', { name: /Adjust deadline/ })).toBeVisible();
      await capture(a, 'v2-monitor-adjust-dialog', w);
      await a.keyboard.press('Escape');
      await a.getByText('Announcements', { exact: true }).click();
      await capture(a, 'v2-monitor-announcements', w);

      await open(a, `/admin/exams/${resultsExam.id}/grading`, () => expect(a.getByRole('heading', { name: 'Regrade', exact: true })).toBeVisible());
      await capture(a, 'v2-grading-regrade', w);
      await a.getByRole('button', { name: /^Grade runs/ }).click();
      await expect(a.getByRole('heading', { name: 'Grade runs' })).toBeVisible();
      await capture(a, 'v2-grading-runs', w);
      await a.getByRole('button', { name: /^Appeals/ }).click();
      await expect(a.getByRole('heading', { name: /Appeals/ }).first()).toBeVisible();
      await capture(a, 'v2-grading-appeals', w);
      await open(a, `/admin/exams/${resultsExam.id}/analytics`, () => expect(a.getByRole('table', { name: 'Item statistics' })).toBeVisible());
      await capture(a, 'v2-analytics', w);
      await open(a, `/admin/exams/${resultsExam.id}/results`, () => expect(a.getByRole('heading', { name: 'Release to students' })).toBeVisible());
      await capture(a, 'v2-admin-results-release', w);
      await open(a, `/admin/exams/${duplicateId}/settings`, () => expect(a.getByRole('group', { name: 'Attempts and retakes' })).toBeVisible());
      await capture(a, 'v2-settings', w);
      await open(a, `/admin/exams/${policyExam.id}/build`, async () => {
        // Below 1100px the paper outline is a drawer behind a toggle (it may already be open).
        if (size.name !== 'desktop') {
          const toggle = a.getByRole('button', { name: /paper outline$/ }).first();
          if (await toggle.isVisible()) {
            if ((await toggle.getAttribute('aria-expanded')) === 'false') await toggle.click();
          } else {
            await a.getByRole('tab', { name: 'Paper' }).click(); // phones: the builder is a set of tabs
          }
        }
        await expect(a.getByRole('group', { name: 'Questions in Pooled part' })).toBeVisible();
      });
      await expect(a.getByRole('list', { name: 'Policies of Pooled part' })).toBeVisible();
      await capture(a, 'v2-builder-policies', w);
      if (size.name === 'desktop') {
        for (const n of [1, 2]) await a.getByRole('checkbox', { name: `Select question ${n}` }).click();
        await expect(a.getByRole('region', { name: 'Bulk actions' })).toBeVisible();
        await capture(a, 'v2-builder-bulk', w);
        await a.getByRole('button', { name: 'Actions for Pooled part' }).click();
        await a.getByRole('menuitem', { name: 'Section settings…' }).click();
        await expect(a.getByRole('dialog', { name: 'Section settings' })).toBeVisible();
        await capture(a, 'v2-builder-node-policy-dialog', w);
        await a.keyboard.press('Escape');
      }
      await open(a, `/admin/exams/${policyExam.id}/summary`, () => expect(a.getByRole('heading', { name: 'Totals' })).toBeVisible());
      await capture(a, 'v2-summary', w);
      await open(a, '/admin/questions', () => expect(a.getByRole('heading', { name: 'Question bank', level: 1 })).toBeVisible());
      const rowBoxes = a.getByRole('table').getByRole('checkbox');
      await expect(rowBoxes.nth(1)).toBeVisible();
      await rowBoxes.nth(1).check();
      await rowBoxes.nth(2).check();
      await capture(a, 'v2-bank-bulk', w);
      await open(a, '/admin/imports', () => expect(a.getByRole('heading', { name: 'Import examinations', level: 1 })).toBeVisible());
      await a.getByLabel('ZIP archive').setInputFiles(SAMPLE_ZIP);
      await expect(a.getByRole('heading', { name: 'paperline-sample-exam.zip' })).toBeVisible();
      await expect(a.getByText('The archive passed every check.')).toBeVisible();
      await capture(a, 'v2-imports-job', w);
      await open(a, '/admin/presets/new', () => expect(a.getByRole('heading', { name: 'New grading preset' })).toBeVisible());
      await a.getByLabel('Strategy', { exact: true }).selectOption({ label: 'MSQ - option groups' });
      await expect(a.getByRole('table', { name: 'Score for each selection' })).toBeVisible();
      await capture(a, 'v2-preset-groups', w);

      const all = [...studentErrors, ...admin.errors, ...taker.errors];
      expect.soft(all, `browser console errors at ${w}px (V2 screens)`).toEqual([]);
      for (const c of contexts) await c.close();
    });
  }
});
