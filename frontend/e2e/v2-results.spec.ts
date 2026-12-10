/**
 * Results V2 through the real UI. One serial story on one examination (two attempts allowed, the
 * highest counts for ranking, seven students): the retake, a granular release, the five result
 * tabs (the Compare tab with a real cohort of seven), regrade preview and apply, an appeal from a
 * student resolved by the administrator, the admin item analysis, the mistake notebook with
 * practice, the performance history and the print layouts.
 *
 * The API only arranges data: the exam, extra students (registered through the public endpoint)
 * and their first attempts.
 */
import fs from 'node:fs';
import { expect, test, type Page } from '@playwright/test';
import { STUDENTS } from './env';
import {
  adminPage,
  apiCall,
  buildExam,
  expectApiError,
  registerStudent,
  startAttempt,
  submitAttemptApi,
  uniqueName,
  userPage,
  writeAnswer,
  type BuiltExam,
} from './helpers';

const SHOTS = 'test-results/screens';
/** One figure of the compare tab (`<div class=stu-stat>` with a label and a value). */
const stat = (page: Page, label: string) => page.locator('.stu-stat').filter({ has: page.getByText(label, { exact: true }) });
const TITLE = uniqueName('E2E results');
const EXTRA_COUNT = 4;

let admin: Page;
let studentA: Page;
let exam: BuiltExam;
let extras: { page: Page; email: string }[] = [];
let attemptOneOfA = '';
let attemptTwoOfA = '';

/** Question order in the paper: three MCQs, one true/false, one numerical. Maximum 4+4+4+1+4 = 17. */
function specs() {
  return [
    {},
    {},
    {},
    { type: 'true_false' as const, title: 'Moons item (true/false)', content_md: 'The Earth has exactly one natural satellite.', definition: {}, answer_key: { correct: true }, preset: 'true-false-1', solution_md: 'True: the Moon (E2E-TF-SOLUTION).' },
    { type: 'numerical' as const, title: 'Gravity item (numerical)', content_md: 'Give g in m/s^2 (two significant figures).', definition: { integer_only: false }, answer_key: { accepted: [{ type: 'exact', value: '9.8' }] }, preset: 'numerical-no-penalty', solution_md: 'g is 9.8 (E2E-NUM-SOLUTION).' },
  ];
}

/** k = number of correct MCQs (0-3); the true/false is right from k>=2, the numerical from k>=3. */
async function takeAttempt(page: Page, examId: string, ids: string[], k: number) {
  const { attemptId, token } = await startAttempt(page, examId);
  for (let i = 0; i < 3; i++) await writeAnswer(page, attemptId, token, ids[i], { payload: { selected: i < k ? 'b' : 'a' } });
  await writeAnswer(page, attemptId, token, ids[3], { payload: { value: k >= 2 } });
  if (k >= 3) await writeAnswer(page, attemptId, token, ids[4], { payload: { value: '9.8' } });
  await submitAttemptApi(page, attemptId, token);
  return attemptId;
}

test.describe.serial('results V2', () => {
  test.beforeAll(async ({ browser }) => {
    test.setTimeout(300_000); // arranges many students and attempts; slow on a loaded machine
    fs.mkdirSync(SHOTS, { recursive: true });
    admin = await adminPage(browser);
    exam = await buildExam(admin, {
      title: TITLE,
      settings: { policies: { attempts: { max_attempts: 2, ranking: 'highest', cooldown_minutes: 0 } } },
      sections: [{ title: 'Mixed', questions: specs() }],
    });
    studentA = await userPage(browser, STUDENTS[0].email);
    const b = await userPage(browser, STUDENTS[1].email);
    const c = await userPage(browser, STUDENTS[2].email);
    extras = [];
    for (let i = 0; i < EXTRA_COUNT; i++) extras.push(await registerStudent(browser, `cohort${i}`));
    attemptOneOfA = await takeAttempt(studentA, exam.id, exam.questionIds, 0); // weak first attempt
    await takeAttempt(b, exam.id, exam.questionIds, 3);
    await takeAttempt(c, exam.id, exam.questionIds, 2);
    const ks = [1, 2, 3, 1];
    for (let i = 0; i < extras.length; i++) await takeAttempt(extras[i].page, exam.id, exam.questionIds, ks[i]);
  });
  test.afterAll(async () => {
    for (const x of extras) await x.page.context().close();
    await admin.context().close();
    await studentA.context().close();
  });

  // ------------------------------------------------------------------------------- retakes

  test('retake: attempt 2 is offered, taken in the console, a third is refused, the highest counts', async () => {
    await studentA.goto('/exams');
    await expect(studentA.getByRole('link', { name: `Start attempt 2 of ${TITLE}` })).toBeVisible();
    await studentA.getByRole('link', { name: `Start attempt 2 of ${TITLE}` }).click();
    await expect(studentA.getByRole('heading', { name: 'Attempt 2 of 2' })).toBeVisible();
    await expect(studentA.getByText(/1 attempt remaining, including this one/)).toBeVisible();
    await studentA.getByRole('checkbox', { name: /I have read these instructions/ }).check();
    await studentA.getByRole('button', { name: /^Start/ }).click();
    await expect(studentA.getByRole('button', { name: 'Submit test' })).toBeVisible();
    attemptTwoOfA = /attempt\/([0-9a-f-]+)/.exec(studentA.url())![1];
    await expect(studentA.getByText('Attempt 2', { exact: false }).first()).toBeVisible(); // header names the attempt

    // Walk the paper: every MCQ "Beta", the true/false "True", the numerical 9.8.
    for (let n = 1; n <= 5; n++) {
      await expect(studentA.getByRole('heading', { name: `Question ${n}`, level: 2 })).toBeVisible();
      if (n <= 3) await studentA.getByRole('radio', { name: /Beta/ }).check();
      else if (n === 4) await studentA.getByRole('radio', { name: /^True$|True/ }).first().check();
      else await studentA.getByRole('textbox').first().fill('9.8');
      await expect(studentA.getByText('Saved', { exact: true })).toBeVisible();
      if (n < 5) await studentA.getByRole('button', { name: 'Save and go to next question' }).click();
      await studentA.waitForTimeout(150); // keep the per-question time data realistic (viewing time is measured by navigation)
    }
    await studentA.getByRole('button', { name: 'Submit test' }).click();
    await studentA.getByRole('button', { name: 'Continue to submit' }).click();
    await studentA.getByRole('button', { name: 'Yes, submit final answers' }).click();
    await expect(studentA).toHaveURL(/\/receipt$/);

    // No third attempt, in the catalogue and on the server.
    await studentA.goto(`/exams/${exam.id}`);
    await expect(studentA.getByRole('status').filter({ hasText: /attempt/i }).first()).toBeVisible();
    await expect(studentA.getByRole('button', { name: /^Start/ })).toHaveCount(0);
    await expectApiError(apiCall(studentA, 'POST', `/api/student/exams/${exam.id}/start`, { acknowledged: true }), 409, 'attempt_limit_reached');

    // Admin: A has two rows; only the highest-scoring attempt (number 2) is ranked.
    await admin.goto(`/admin/exams/${exam.id}/results`);
    const table = admin.getByRole('table', { name: 'Results per student' });
    const rowsOfA = table.getByRole('row', { name: /Student A a@paperline/ });
    await expect(rowsOfA).toHaveCount(2);
    await expect(admin.getByText(/Ranking policy:.*highest/i)).toBeVisible();
    const attempt2 = rowsOfA.filter({ hasText: /counts/ });
    await expect(attempt2).toHaveCount(1);
    await expect(rowsOfA.filter({ hasText: 'not counted' })).toHaveCount(1);
    await expect(attempt2.locator('td').first()).toHaveText(/^[1-3]/); // ranked
    await expect(rowsOfA.filter({ hasText: 'not counted' }).locator('td').first()).toHaveText('—');
    await expect(admin.getByText('Statistics cover the highest-scoring attempt of each student')).toBeVisible();
    await admin.screenshot({ path: `${SHOTS}/v2-results-admin-retakes-1440.png`, fullPage: true });
  });

  // ------------------------------------------------------------------------------- release

  test('granular release: scores only hides the answers; solutions follow after the exam is closed', async () => {
    await apiCall(admin, 'POST', `/api/admin/exams/${exam.id}/close`);
    await admin.goto(`/admin/exams/${exam.id}/results`);
    await expect(admin.getByRole('heading', { name: 'Release to students' })).toBeVisible();
    await admin.getByRole('checkbox', { name: /^Scores/ }).check();
    await admin.getByRole('button', { name: 'Save release settings' }).click();
    await expect(admin.getByText('Release settings saved.')).toBeVisible();

    await studentA.goto(`/results/${attemptTwoOfA}`);
    await expect(studentA.locator('.stu-score-value')).toBeVisible();
    await expect(studentA.getByText('The detailed breakdown has not been released.')).toBeVisible();
    for (const tab of ['Time', 'Sections', 'Compare', 'Solutions']) {
      await expect(studentA.getByRole('navigation', { name: 'Result sections' }).getByRole('link', { name: new RegExp(`^${tab}.*not released`) })).toBeVisible();
    }
    await studentA.getByRole('navigation', { name: 'Result sections' }).getByRole('link', { name: /^Solutions/ }).click();
    await expect(studentA.getByText(/release|released/i).first()).toBeVisible();
    await expect(studentA.getByText('E2E-TF-SOLUTION')).toHaveCount(0);
    await expectApiError(apiCall(studentA, 'GET', `/api/student/attempts/${attemptTwoOfA}/review`), 403, 'solutions_not_released');

    // Everything else.
    await admin.goto(`/admin/exams/${exam.id}/results`);
    for (const flag of [/^Breakdown/, /^Ranks/, /^Cohort statistics/, /^Own responses/, /^Answer keys/, /^Worked solutions/]) {
      await admin.getByRole('checkbox', { name: flag }).check();
    }
    await admin.getByRole('button', { name: 'Save release settings' }).click();
    await expect(admin.getByText('Release settings saved.')).toBeVisible();
    await expect(admin.getByText(/^Released/).first()).toBeVisible();
  });

  // ------------------------------------------------------------------------------- result tabs

  test('result tabs render real data: overview, time, sections, compare (seven students), solutions', async () => {
    const tabs = studentA.getByRole('navigation', { name: 'Result sections' });
    await studentA.goto(`/results/${attemptTwoOfA}`);
    await expect(studentA.locator('.stu-score-value')).toHaveText(/^17\s*\/\s*17$/);
    await expect(studentA.getByRole('heading', { name: 'Questions', level: 2 })).toBeVisible();
    await expect(studentA.getByRole('heading', { name: 'Accuracy and partial credit' })).toBeVisible();
    await expect(studentA.getByText('Attempt 2 ·')).toBeVisible();

    await tabs.getByRole('link', { name: 'Time' }).click();
    await expect(studentA.getByRole('heading', { name: 'Time data coverage' })).toBeVisible();
    await expect(studentA.getByRole('heading', { name: 'Viewing time per question' })).toBeVisible();

    await tabs.getByRole('link', { name: 'Sections' }).click();
    await expect(studentA.getByRole('heading', { name: 'Sections and subsections' })).toBeVisible();
    await expect(studentA.getByRole('row', { name: /Mixed/ })).toBeVisible();
    await expect(studentA.getByRole('heading', { name: 'By question type' })).toBeVisible();

    await tabs.getByRole('link', { name: 'Compare' }).click();
    await expect(studentA.getByRole('heading', { name: 'Your place in the cohort' })).toBeVisible();
    // Seven students, one counted attempt each (A's counted attempt is the retake).
    await expect(stat(studentA, 'Participants')).toContainText('7');
    await expect(stat(studentA, 'Rank')).toContainText(/1 of 7|2 of 7/);
    await expect(stat(studentA, 'Cohort mean')).toContainText(/\d/);
    await expect(stat(studentA, 'Cohort median')).toContainText(/\d/);
    await expect(stat(studentA, 'Percentile')).toContainText('%');
    await expect(studentA.getByRole('heading', { name: 'Sections against the cohort' })).toBeVisible();
    await expect(studentA.getByRole('row', { name: /Mixed/ })).not.toContainText('fewer than 5');
    await studentA.screenshot({ path: `${SHOTS}/v2-results-compare-1440.png`, fullPage: true });

    // Attempt 1 does not count under "highest": the compare tab says so.
    await studentA.goto(`/results/${attemptOneOfA}/compare`);
    await expect(studentA.getByText('This attempt does not count for ranking.')).toBeVisible();

    await studentA.goto(`/results/${attemptTwoOfA}/solutions`);
    await expect(studentA.getByText('E2E-TF-SOLUTION')).toBeVisible();
    await expect(studentA.getByText('E2E-NUM-SOLUTION')).toBeVisible();

    // Results list shows both attempts and which one counts.
    await studentA.goto('/results');
    const mine = studentA.getByRole('table', { name: 'My attempts' }).getByRole('row', { name: new RegExp(TITLE) });
    await expect(mine).toHaveCount(2);
    await expect(mine.filter({ hasText: 'Does not count' })).toHaveCount(1);
    await expect(mine.filter({ hasText: /Counts/ }).filter({ hasNotText: 'Does not count' })).toHaveCount(1);
  });

  // ------------------------------------------------------------------------------- admin analytics

  test('admin analytics: score summary and an item table that includes the true/false item', async () => {
    await admin.goto(`/admin/exams/${exam.id}/analytics`);
    await expect(admin.getByRole('heading', { name: 'Score summary' })).toBeVisible();
    await expect(admin.getByRole('heading', { name: 'Item analysis' })).toBeVisible();
    const items = admin.getByRole('table', { name: 'Item statistics' });
    await expect(items).toBeVisible();
    await expect(items.getByRole('row', { name: /Moons item \(true\/false\)/ })).toBeVisible();
    await expect(items.getByRole('row', { name: /Gravity item \(numerical\)/ })).toBeVisible();
    await expect(items.getByRole('row')).toHaveCount(6); // header + five items
    await admin.getByRole('button', { name: /Responses to Moons item/ }).click();
    await expect(admin.getByRole('dialog').or(admin.getByRole('complementary')).first()).toBeVisible();
    await admin.keyboard.press('Escape');
    await admin.screenshot({ path: `${SHOTS}/v2-results-analytics-1440.png`, fullPage: true });
  });

  // ------------------------------------------------------------------------------- appeals

  test('appeal: a student reports a question, the administrator rejects it with a reply the student reads', async () => {
    await studentA.goto(`/results/${attemptTwoOfA}/review`);
    const card = studentA.getByRole('article').filter({ hasText: 'Give g in m/s^2' });
    await card.getByRole('button', { name: 'Report an issue' }).click();
    const form = studentA.getByRole('form', { name: /Report an issue with question 5/ });
    await form.getByLabel('What is wrong?').selectOption('ambiguous');
    await form.getByLabel('Explain briefly').fill('The significant figures are not stated clearly enough (E2E-APPEAL).');
    await form.getByRole('button', { name: 'Send report' }).click();
    await expect(card.getByText('Your report:')).toBeVisible();
    // One active report per question.
    await expect(card.getByRole('button', { name: 'Report an issue' })).toHaveCount(0);

    await admin.goto(`/admin/exams/${exam.id}/grading`);
    await admin.getByRole('button', { name: /^Appeals/ }).click();
    await admin.getByRole('button', { name: 'Review appeal from Student A' }).click();
    const dialog = admin.getByRole('dialog', { name: /Appeal from Student A/ });
    await expect(dialog).toContainText('E2E-APPEAL');
    await dialog.getByLabel('Move to').selectOption('rejected');
    await expect(dialog.getByRole('button', { name: 'Save' })).toBeDisabled(); // a rejection needs a reply
    await dialog.getByLabel(/Response to the student/).fill('The wording is deliberate; the key stands (E2E-REPLY).');
    await dialog.getByRole('button', { name: 'Save' }).click();
    await expect(dialog).toHaveCount(0);

    await studentA.reload();
    await expect(studentA.getByRole('article').filter({ hasText: 'Give g in m/s^2' }).getByText('E2E-REPLY', { exact: false })).toBeVisible();
  });

  // ------------------------------------------------------------------------------- regrade

  test('regrade: preview shows the effect, apply drops a question and the scores change', async () => {
    const before = await apiCall<{ rows: { student: { display_name: string }; attempt_number: number; score: { exact: string }; max_score: { exact: string } }[] }>(admin, 'GET', `/api/admin/exams/${exam.id}/results`);
    const aRow = before.rows.find((r) => r.student.display_name === 'Student A' && r.attempt_number === 2)!;
    expect(aRow.max_score.exact).toBe('17');

    await admin.goto(`/admin/exams/${exam.id}/grading`);
    await expect(admin.getByRole('heading', { name: 'Regrade', exact: true })).toBeVisible();
    const select = admin.locator('#adj-q');
    await select.selectOption({ label: (await select.locator('option', { hasText: 'Gravity item' }).innerText()).trim() });
    await expect(admin.locator('#adj-kind')).toHaveValue('drop');
    await admin.getByRole('button', { name: 'Add to regrade' }).click();
    await expect(admin.getByRole('heading', { name: 'Adjustments in this regrade (1)' })).toBeVisible();
    await admin.getByLabel(/^Reason/).fill('E2E: the numerical question was ambiguous (appeal).');
    await expect(admin.getByRole('button', { name: 'Apply regrade…' })).toBeDisabled(); // preview first
    await admin.getByRole('button', { name: 'Preview effect' }).click();
    await expect(admin.getByRole('heading', { name: 'Preview: nothing has been changed yet' })).toBeVisible();
    const summary = admin.getByRole('group', { name: 'Preview summary' }).or(admin.locator('dl[aria-label="Preview summary"]'));
    await expect(summary).toContainText('Marks change');
    await expect(summary).toContainText('Maximum changes');
    await expect(admin.getByRole('table', { name: 'Old and new marks per student' })).toBeVisible();
    // Nothing is stored yet.
    const unchanged = await apiCall<{ rows: { score: { exact: string } }[] }>(admin, 'GET', `/api/admin/exams/${exam.id}/results`);
    expect(unchanged.rows.map((r) => r.score.exact)).toEqual(before.rows.map((r) => r.score.exact));

    await admin.getByRole('button', { name: 'Apply regrade…' }).click();
    await admin.getByRole('dialog', { name: 'Apply this regrade?' }).getByRole('button', { name: 'Apply regrade' }).click();
    await expect(admin.getByText(/Regrade applied as grade revision 2/)).toBeVisible();

    const after = await apiCall<{ rows: { student: { display_name: string }; attempt_number: number; score: { exact: string }; max_score: { exact: string } }[] }>(admin, 'GET', `/api/admin/exams/${exam.id}/results`);
    const aAfter = after.rows.find((r) => r.student.display_name === 'Student A' && r.attempt_number === 2)!;
    expect(aAfter.max_score.exact).toBe('13'); // the dropped question leaves the denominator
    expect(aAfter.score.exact).toBe('13'); // 4 + 4 + 4 + 1
    // Students read the new revision in place.
    await studentA.goto(`/results/${attemptTwoOfA}`);
    await expect(studentA.locator('.stu-score-value')).toHaveText(/^13\s*\/\s*13$/);
    await expect(studentA.getByText(/Grade revision 2/)).toBeVisible();
    await admin.goto(`/admin/exams/${exam.id}/grading`);
    await admin.getByRole('button', { name: /^Grade runs/ }).click();
    await expect(admin.getByText(/ambiguous \(appeal\)/).first()).toBeVisible();
  });

  // ------------------------------------------------------------------------------- learning

  test('mistake notebook: collect, filter, practise, get feedback; history shows both attempts', async () => {
    // Student B-like path with mistakes: attempt 1 of Student A had every MCQ wrong.
    await studentA.goto('/learning');
    await expect(studentA.getByRole('heading', { name: 'Mistake notebook', level: 1 })).toBeVisible();
    await studentA.getByRole('button', { name: 'Collect new mistakes' }).first().click();
    const entries = studentA.getByRole('region', { name: 'Notebook entries' });
    await expect(entries.getByRole('listitem').first()).toBeVisible({ timeout: 15_000 });
    await expect(studentA.getByText(/\d+ entr(y|ies)/)).toBeVisible();
    // Weak topics side panel exists (even when everything is "untagged").
    await expect(studentA.getByRole('heading', { name: 'Weak topics' })).toBeVisible();
    // Open the first entry: the solution and a note field are shown, and a note can be saved.
    await entries.getByRole('button', { expanded: false }).first().click();
    await studentA.getByLabel('Personal note').first().fill('Check the option order (E2E-NOTE).');
    await studentA.getByRole('button', { name: 'Save note and tags' }).first().click();

    // Narrow the list to this examination (the demo data also left entries in the notebook).
    await studentA.getByLabel('Examination').selectOption({ label: TITLE });
    await expect(studentA.getByText('4 entries')).toBeVisible(); // attempt 1: three wrong choices and the wrong true/false
    await studentA.getByRole('button', { name: 'Select all shown' }).click();
    await studentA.getByRole('button', { name: 'Practise selected' }).click();
    await expect(studentA).toHaveURL(/\/learning\/practice\/[0-9a-f-]+/);
    const article = studentA.getByRole('article', { name: /^Question 1$/ });
    await expect(article).toBeVisible();
    await expect(studentA.getByText('Practice is for learning only')).toBeVisible();
    // Answer by type: choice -> Beta, true/false -> True, numerical -> 9.8.
    const radio = article.getByRole('radio', { name: /Beta/ });
    if (await radio.count()) await radio.first().check();
    else if (await article.getByRole('radio', { name: /True/ }).count()) await article.getByRole('radio', { name: /True/ }).first().check();
    else await article.getByRole('textbox').first().fill('9.8');
    await article.getByRole('button', { name: 'Check answer' }).click();
    const feedback = studentA.getByRole('status').filter({ hasText: /Correct|Incorrect|Partial/ }).first();
    await expect(feedback).toBeVisible();
    await expect(studentA.getByText('Correct answer', { exact: true })).toBeVisible();
    await studentA.screenshot({ path: `${SHOTS}/v2-results-practice-1440.png`, fullPage: true });

    // History: both attempts of the exam appear in one group.
    await studentA.goto('/history');
    await expect(studentA.getByRole('heading', { name: 'Performance history', level: 1 })).toBeVisible();
    await expect(studentA.getByRole('heading', { name: TITLE, level: 2 })).toBeVisible();
    await expect(studentA.locator(`section[aria-labelledby^="h-"]`).filter({ hasText: TITLE }).getByRole('row')).not.toHaveCount(1);
  });

  // ------------------------------------------------------------------------------- print

  test('print views: result report and notebook render in print media', async () => {
    await studentA.emulateMedia({ media: 'print' });
    await studentA.goto(`/results/${attemptTwoOfA}`);
    await expect(studentA.getByText(/^Printed /)).toBeVisible(); // print-only line
    await expect(studentA.getByRole('navigation', { name: 'Result sections' })).toBeHidden(); // screen chrome is removed
    await expect(studentA.getByRole('button', { name: 'Print report' })).toBeHidden();
    await expect(studentA.locator('.stu-score-value')).toBeVisible();
    await studentA.screenshot({ path: `${SHOTS}/v2-results-print-result-1440.png`, fullPage: true });
    await studentA.goto(`/results/${attemptTwoOfA}/compare`);
    await expect(studentA.getByRole('heading', { name: 'Your place in the cohort' })).toBeVisible();
    await studentA.screenshot({ path: `${SHOTS}/v2-results-print-compare-1440.png`, fullPage: true });
    await studentA.goto('/learning');
    await expect(studentA.getByText(/^Mistake notebook · printed/)).toBeVisible();
    await expect(studentA.getByRole('navigation', { name: 'Learning' })).toBeHidden();
    await studentA.screenshot({ path: `${SHOTS}/v2-results-print-notebook-1440.png`, fullPage: true });
    await studentA.emulateMedia({ media: 'screen' });
  });
});
