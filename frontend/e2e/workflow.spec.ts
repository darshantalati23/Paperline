/**
 * The complete product workflow through the real UI, in one serial story:
 * an administrator authors and publishes an examination (settings, a custom
 * grading preset, manual questions, a ZIP import, reordering), two students
 * sit it, the administrator monitors, closes and releases it, and a student
 * reads her result and review.
 *
 * Only the UI is used for the behaviour under test; the API is read (never
 * written) to double-check what the UI stored.
 */
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';
import { ADMIN, STUDENTS } from './env';
import { apiCall, countdownSeconds, localDateTimeInput, login, uniqueName } from './helpers';

const TITLE = uniqueName('E2E workflow');
const PRESET_KEY = `e2e-mcq-${Date.now().toString(36)}`;
const PRESET_NAME = `E2E MCQ +2 / -0.5 ${Date.now().toString(36)}`;
const ZIP = fileURLToPath(new URL('../../docs/samples/paperline-sample-exam.zip', import.meta.url));

// Marking scheme used for the hand computation of the expected scores.
//   Q "Beta": MCQ, custom preset +2 correct / -0.5 incorrect, correct option b
//   Q "Prime": MSQ, msq-jee-advanced (full 4, +1 per correct if no wrong, -2 if any wrong), correct a + c
//   Q "Gravity": numerical, numerical-no-penalty (+4 / 0), accepted 9.8 (exact)
// Imported sample questions are left unanswered by both students (0 marks each).
const SOLUTION = 'Beta is correct because E2E-WORKFLOW-SOLUTION says so.';

let examId = '';
let admin: Page;
const receipts: Record<string, string> = {};

test.describe.serial('complete workflow', () => {
  test.beforeAll(async ({ browser }) => {
    admin = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  });
  test.afterAll(async () => {
    await admin.context().close();
  });

  const adminNav = (name: string) => admin.getByRole('navigation', { name: 'Administration' }).getByRole('link', { name });
  const editor = () => admin.getByRole('main', { name: 'Question editor' });
  // Markdown fields also expose an upload input and a preview with the same label: target the textbox.
  const box = (name: string) => editor().getByRole('textbox', { name, exact: true });

  test('admin creates an examination from "New examination"', async () => {
    await login(admin, ADMIN.email, ADMIN.password);
    await expect(admin.getByRole('heading', { name: 'Examinations', level: 1 })).toBeVisible();
    await admin.getByRole('button', { name: 'New examination' }).click();
    await admin.getByLabel('Title').fill(TITLE);
    await admin.getByRole('button', { name: 'Create examination' }).click();
    await expect(admin).toHaveURL(/\/admin\/exams\/[0-9a-f-]+\/build/);
    examId = /exams\/([0-9a-f-]+)\//.exec(admin.url())![1];
    await expect(admin.getByRole('heading', { name: TITLE, level: 1 })).toBeVisible();
    await expect(admin.getByText('draft', { exact: true })).toBeVisible();
  });

  test('settings: window open now for 30 minutes, free navigation, saved', async () => {
    await admin.getByRole('link', { name: 'Settings', exact: true }).click();
    await expect(admin.getByRole('group', { name: 'Timing' })).toBeVisible();
    await admin.getByLabel('Timing mode').selectOption('window');
    await admin.getByLabel('Duration (minutes)').fill('30');
    await admin.getByLabel('Opens at').fill(localDateTimeInput(new Date(Date.now() - 5 * 60_000)));
    await admin.getByLabel('Closes at').fill(localDateTimeInput(new Date(Date.now() + 2 * 24 * 3600_000)));
    await admin.getByLabel('Navigation', { exact: true }).selectOption('free');
    await admin.getByLabel('Short description').fill('End-to-end workflow paper.');
    // The save control must reflect reality: dirty until saved.
    await expect(admin.getByText('Unsaved changes')).toBeVisible();
    await admin.getByRole('button', { name: 'Save settings' }).click();
    await expect(admin.getByRole('status').filter({ hasText: /^Saved$/ })).toBeVisible();
    await expect(admin.getByRole('button', { name: 'Save settings' })).toBeDisabled();

    // What the UI saved is what the server holds.
    const exam = await apiCall<{ timing_mode: string; duration_seconds: number; policies: { navigation: { mode: string } } }>(
      admin, 'GET', `/api/admin/exams/${examId}`);
    expect(exam.timing_mode).toBe('window');
    expect(exam.duration_seconds).toBe(1800);
    expect(exam.policies.navigation.mode).toBe('free');
  });

  test('preset editor: custom fixed preset shows its truth table before saving', async () => {
    await adminNav('Grading presets').click();
    await admin.getByRole('link', { name: 'New preset' }).click();
    await admin.getByLabel('Key').fill(PRESET_KEY);
    await admin.getByLabel('Name').fill(PRESET_NAME);
    await admin.getByLabel('Marks for a correct answer').fill('2');
    await admin.getByLabel('Marks for an incorrect answer').fill('-0.5');

    // Before Save: the checks pass, the student-facing line and the table reflect the new numbers.
    await expect(admin.getByRole('heading', { name: /What students see/ })).toBeVisible();
    await expect(admin.getByText('+2 correct, −0.5 incorrect, 0 unanswered').first()).toBeVisible();
    const table = admin.getByRole('table', { name: 'Score for each selection' });
    await expect(table).toBeVisible();
    await expect(table.getByRole('row', { name: /^b 2 Correct/ })).toBeVisible();
    await expect(table.getByRole('row', { name: /^a −0\.5 Incorrect/ })).toBeVisible();

    await admin.getByRole('button', { name: 'Create preset (version 1)' }).click();
    await expect(admin).toHaveURL(new RegExp(`/admin/presets/${PRESET_KEY}$`));
    await expect(admin.getByRole('heading', { name: PRESET_NAME, level: 1 })).toBeVisible();
  });

  /** Open this exam's builder through the UI (list -> exam). */
  async function openBuilder() {
    await adminNav('Examinations').click();
    await admin.getByRole('link', { name: TITLE, exact: true }).click();
    await expect(admin).toHaveURL(/\/build/);
  }

  /** Wait for the question editor's autosave to report "Saved". */
  const savedIndicator = () => editor().getByRole('status').filter({ hasText: /Saved|Saving|Unsaved/ }).first();

  async function addQuestion(typeLabel: RegExp, number: number) {
    await admin.getByRole('button', { name: 'Actions for Section 1' }).click();
    await admin.getByRole('menuitem', { name: 'Add new question' }).click();
    await admin.getByRole('radio', { name: typeLabel }).check();
    await admin.getByRole('button', { name: 'Create question' }).click();
    // Wait for the *new* question's editor (the previous one is still on screen until it loads).
    await expect(editor().getByRole('heading', { name: new RegExp(`^Question ${number}\\b`) })).toBeVisible();
  }

  test('manual entry: MCQ with the custom preset', async () => {
    await openBuilder();
    await admin.getByRole('button', { name: 'Add a question' }).click();
    await admin.getByRole('radio', { name: /Single choice/ }).check();
    await admin.getByRole('button', { name: 'Create question' }).click();
    await expect(editor().getByRole('heading', { name: /Question 1/ })).toBeVisible();

    await box('Title').fill('Beta question');
    await box('Question text').fill('Which option is **Beta**?');
    await box('Option A content').fill('Alpha');
    await box('Option B content').fill('Beta');
    await box('Option C content').fill('Gamma');
    await box('Option D content').fill('Delta');
    await editor().getByRole('radio', { name: 'Option B is correct' }).check();
    await box('Detailed solution').fill(SOLUTION);

    // Choose the custom preset: it is staged, previewed, then applied.
    const grading = admin.getByRole('complementary', { name: 'Grading and details' });
    await grading.getByLabel('Grading preset').selectOption({ label: PRESET_NAME });
    await expect(grading.getByText('+2 correct, −0.5 incorrect, 0 unanswered')).toBeVisible();
    await grading.getByRole('button', { name: 'Apply grading' }).click();
    await expect(grading.getByText('No problems found.')).toBeVisible();
    await expect(savedIndicator()).toHaveText('Saved');
  });

  test('manual entry: MSQ with a partial-credit preset', async () => {
    await addQuestion(/Multiple select/, 2);
    await box('Title').fill('Prime question');
    await box('Question text').fill('Select the **prime** numbers.');
    await box('Option A content').fill('2');
    await box('Option B content').fill('4');
    await box('Option C content').fill('3');
    await box('Option D content').fill('6');
    await editor().getByRole('checkbox', { name: 'Option A is correct' }).check();
    await editor().getByRole('checkbox', { name: 'Option C is correct' }).check();
    await box('Detailed solution').fill('2 and 3 are prime (E2E-WORKFLOW-SOLUTION-MSQ).');

    // The suggested partial-credit preset is applied and its scoring table is shown to the author.
    const grading = admin.getByRole('complementary', { name: 'Grading and details' });
    await expect(grading.getByLabel('Grading preset')).toHaveValue(/^msq-jee-advanced@/);
    await expect(grading.getByRole('heading', { name: 'How every selection scores' })).toBeVisible();
    await expect(grading.getByText('No problems found.')).toBeVisible();
    await expect(savedIndicator()).toHaveText('Saved');
  });

  test('manual entry: numerical question', async () => {
    await addQuestion(/Numerical answer/, 3);
    await box('Title').fill('Gravity question');
    await box('Question text').fill('What is g in m/s² near the Earth surface (to one decimal)?');
    await editor().getByLabel('Accepted rule 1 value').fill('9.8');
    await box('Detailed solution').fill('g is 9.8 (E2E-WORKFLOW-SOLUTION-NUM).');
    const grading = admin.getByRole('complementary', { name: 'Grading and details' });
    await expect(grading.getByLabel('Grading preset')).toHaveValue(/^numerical-no-penalty@/);
    await expect(grading.getByText('No problems found.')).toBeVisible();
    await expect(savedIndicator()).toHaveText('Saved');
    // Three questions now sit in Section 1.
    await expect(admin.getByRole('group', { name: 'Questions in Section 1' }).getByRole('treeitem')).toHaveCount(3);
  });

  test('ZIP import: merge the sample archive into this draft', async () => {
    await adminNav('Imports').click();
    await expect(admin.getByRole('heading', { name: 'Import examinations' })).toBeVisible();
    await admin.getByLabel('ZIP archive').setInputFiles(ZIP);
    await expect(admin.getByRole('heading', { name: 'paperline-sample-exam.zip' })).toBeVisible();
    await expect(admin.getByText('The archive passed every check.')).toBeVisible();

    await admin.getByRole('radio', { name: 'Merge into an existing draft examination' }).check();
    await admin.getByLabel('Draft to merge into').selectOption({ label: TITLE });

    // Resolve conflicts when the question bank already holds this archive (re-runs against a used database).
    if (await admin.getByRole('heading', { name: /Duplicate questions/ }).isVisible()) {
      await admin.getByRole('button', { name: 'Import as a copy' }).click();
    }
    if (await admin.getByRole('heading', { name: /Grading preset conflicts/ }).isVisible()) {
      for (const radio of await admin.getByRole('radio', { name: /Use the library preset/ }).all()) await radio.check();
    }

    await admin.getByRole('button', { name: 'Commit: merge into draft' }).click();
    await expect(admin.getByRole('heading', { name: 'Questions merged into the draft' })).toBeVisible();
  });

  test('reorder: move a question up and the order persists', async () => {
    await openBuilder();
    const inSection1 = () => admin.getByRole('group', { name: 'Questions in Section 1' }).getByRole('treeitem');
    await expect(inSection1()).toHaveCount(3);
    await expect(inSection1().nth(0)).toContainText('Beta question');
    await expect(inSection1().nth(2)).toContainText('Gravity question');

    await inSection1().nth(2).getByRole('button', { name: /Gravity question/ }).click();
    await admin.getByRole('button', { name: 'Move question up' }).click();
    await expect(inSection1().nth(1)).toContainText('Gravity question');
    await admin.getByRole('button', { name: 'Move question up' }).click();
    await expect(inSection1().nth(0)).toContainText('Gravity question');
    await expect(inSection1().nth(1)).toContainText('Beta question');
    await expect(inSection1().nth(2)).toContainText('Prime question');

    // Persisted: a full reload shows the same order, and so does the server.
    await admin.reload();
    await expect(inSection1().nth(0)).toContainText('Gravity question');
    await expect(inSection1().nth(1)).toContainText('Beta question');
    await expect(inSection1().nth(2)).toContainText('Prime question');
    const tree = await apiCall<{ sections: { title: string; items: { question: { title: string } }[] }[] }>(
      admin, 'GET', `/api/admin/exams/${examId}/tree`);
    expect(tree.sections[0].items.map((i) => i.question.title)).toEqual(['Gravity question', 'Beta question', 'Prime question']);
  });

  test('summary: checks pass and the examination is published', async () => {
    await admin.getByRole('link', { name: 'Summary', exact: true }).click();
    await expect(admin.getByRole('heading', { name: 'Totals' })).toBeVisible();
    await admin.getByRole('button', { name: 'Publish', exact: true }).click();
    await admin.getByRole('dialog', { name: 'Publish this examination?' }).getByRole('button', { name: 'Publish' }).click();
    await expect(admin.getByText(/Published as version 1/)).toBeVisible();
    await expect(admin.getByRole('heading', { name: TITLE, level: 1 }).locator('..').getByText('published', { exact: true })).toBeVisible();
  });

  // ---------------------------------------------------------------- students

  /** The answers each student gives to the three hand-authored questions. */
  type Answers = { beta: string; prime: string[]; gravity: string; markPrime?: boolean };

  /**
   * Walk the free-navigation paper with Save & Next, answering the three
   * authored questions wherever they appear (their position changed when the
   * author reordered them). Imported sample questions are left unanswered.
   */
  async function walkAndAnswer(page: Page, a: Answers, onMidway?: () => Promise<void>) {
    const total = 16;
    let answered = 0;
    for (let n = 1; n <= total; n++) {
      await expect(page.getByRole('heading', { name: `Question ${n}`, level: 2 })).toBeVisible();
      const pane = page.getByRole('main', { name: 'Question' });
      const text = await pane.innerText();
      let marked = false;
      if (text.includes('Which option is Beta')) {
        await pane.getByRole('radio', { name: new RegExp(`\\. ${a.beta}$`) }).check();
        answered++;
      } else if (text.includes('Select the prime numbers')) {
        for (const o of a.prime) await pane.getByRole('checkbox', { name: new RegExp(`\\. ${o}$`) }).check();
        answered++;
        marked = !!a.markPrime;
      } else if (text.includes('What is g in')) {
        await pane.getByRole('textbox', { name: 'Your answer' }).fill(a.gravity);
        answered++;
      }
      if (onMidway && n === 3) await onMidway();
      if (n === total) break;
      await page
        .getByRole('button', { name: marked ? 'Mark for review and go to next question' : 'Save and go to next question' })
        .click();
    }
    return answered;
  }

  async function startAs(page: Page, user: { email: string; password: string }) {
    await login(page, user.email, user.password);
    await expect(page.getByRole('heading', { name: 'Examinations', level: 1 })).toBeVisible();
    const available = page.getByRole('region', { name: /Available now/ });
    await expect(available.getByRole('link', { name: TITLE, exact: true })).toBeVisible();
    await page.getByRole('link', { name: `View instructions for ${TITLE}` }).click();
    await expect(page.getByRole('heading', { name: TITLE, level: 1 })).toBeVisible();
    await expect(page.getByRole('region', { name: 'Instructions' })).toBeVisible();
    await expect(page.getByRole('table', { name: 'Sections of the examination' })).toBeVisible();
    // Start stays disabled until the instructions are acknowledged.
    const start = page.getByRole('button', { name: 'Start examination' });
    await expect(start).toBeDisabled();
    await page.getByRole('checkbox', { name: /I have read these instructions/ }).check();
    await start.click();
    await expect(page.getByRole('button', { name: 'Submit test' })).toBeVisible();
  }

  async function submitAndGetReceipt(page: Page, section1Row?: RegExp): Promise<string> {
    await page.getByRole('button', { name: 'Submit test' }).click();
    const summary = page.getByRole('dialog', { name: 'Submit test — summary' });
    await expect(summary).toBeVisible();
    await expect(summary.getByRole('row', { name: /^Total/ })).toBeVisible();
    if (section1Row) await expect(summary.getByRole('row', { name: section1Row })).toBeVisible();
    await summary.getByRole('button', { name: 'Continue to submit' }).click();
    const final = page.getByRole('dialog', { name: 'Submit your test?' });
    await expect(final).toContainText('This cannot be undone');
    await final.getByRole('button', { name: 'Yes, submit final answers' }).click();
    await expect(page).toHaveURL(/\/receipt$/);
    await expect(page.getByRole('heading', { name: TITLE, level: 1 })).toBeVisible();
    const code = (await page.locator('code.stu-code').first().innerText()).trim();
    expect(code).toMatch(/\S{6,}/);
    return code;
  }

  test('student asha: catalogue, instructions, answer, mark for review, refresh, submit, receipt', async ({ browser }) => {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
    await startAs(page, STUDENTS[0]);

    // Refresh mid-attempt: answers persist and the countdown keeps running from the server deadline.
    let before = 0;
    const midway = async () => {
      before = await countdownSeconds(page);
    };
    const answered = await walkAndAnswer(
      page,
      { beta: 'Beta', prime: ['2', '3'], gravity: '9.8', markPrime: false },
      midway,
    );
    expect(answered).toBe(3);
    await page.reload();
    await expect(page.getByRole('button', { name: 'Submit test' })).toBeVisible();
    expect(await countdownSeconds(page)).toBeLessThanOrEqual(before);
    expect(await countdownSeconds(page)).toBeGreaterThan(before - 120);
    // The three answers survived the refresh (they are read back from the server): Section 1 shows 3 answered.
    receipts.asha = await submitAndGetReceipt(page, /^Section 1 3 0 0 0 0$/);
    await page.context().close();
  });

  test('student rohan: different answers, mark for review, submit', async ({ browser }) => {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
    await startAs(page, STUDENTS[1]);
    // Wrong MCQ, a wrong MSQ selection (marked for review but still evaluated) and a wrong number.
    await walkAndAnswer(page, { beta: 'Alpha', prime: ['2', '4'], gravity: '5', markPrime: true });
    // The palette reports the marked-and-answered state.
    await page.getByRole('button', { name: 'Submit test' }).click();
    const summary = page.getByRole('dialog', { name: 'Submit test — summary' });
    await expect(summary.getByRole('row', { name: /^Section 1 2 0 0 1 0$/ })).toBeVisible();
    await summary.getByRole('button', { name: 'Return to the exam' }).click();
    receipts.rohan = await submitAndGetReceipt(page);
    expect(receipts.rohan).not.toBe(receipts.asha);
    await page.context().close();
  });

  test('admin monitor shows both attempts submitted, then closes the examination', async () => {
    await admin.goto(`/admin/exams/${examId}/monitor`);
    const stats = admin.locator('dl[aria-label^="Attempt counts"]');
    await expect(stats.locator('div', { hasText: 'Submitted' }).first()).toContainText('2');
    await expect(stats.locator('div', { hasText: 'In progress' }).first()).toContainText('0');
    const rows = admin.getByRole('table', { name: 'Attempts' });
    await expect(rows.getByRole('row', { name: /Student A/ })).toBeVisible();
    await expect(rows.getByRole('row', { name: /Student B/ })).toBeVisible();

    await admin.getByRole('button', { name: 'Close examination' }).click();
    await admin.getByRole('dialog', { name: 'Close the examination?' }).getByRole('button', { name: 'Close examination' }).click();
    await expect(admin.getByText(/^Closed /)).toBeVisible();
    await expect(admin.getByRole('button', { name: 'Close examination' })).toHaveCount(0);
  });

  test('admin results: release scores and solutions, two rows, CSV export works', async () => {
    await admin.getByRole('link', { name: 'Results', exact: true }).click();
    await expect(admin.getByRole('heading', { name: 'Release to students' })).toBeVisible();
    for (const flag of [/^Scores/, /^Breakdown/, /^Ranks/, /^Cohort statistics/, /^Own responses/, /^Answer keys/, /^Worked solutions/]) {
      await admin.getByRole('checkbox', { name: flag }).check();
    }
    await admin.getByRole('button', { name: 'Save release settings' }).click();
    await expect(admin.getByText('Release settings saved.')).toBeVisible();
    await expect(admin.getByText(/^Released/).first()).toBeVisible();

    const table = admin.getByRole('table', { name: 'Results per student' });
    await expect(table.getByRole('row')).toHaveCount(3); // header + two students
    // Hand computation from the marking scheme at the top of this file:
    //   asha  = Beta +2, Prime {2,3} = the full correct set +4, Gravity 9.8 +4, 13 blanks 0  -> 10
    //   rohan = Beta wrong -0.5, Prime {2,4} contains a wrong option -2, Gravity 5 wrong 0   -> -2.5
    await expect(table.getByRole('row', { name: /Student A a@paperline/ })).toContainText(/\b10\b/);
    await expect(table.getByRole('row', { name: /Student B b@paperline/ })).toContainText('−2.5');

    const href = await admin.getByRole('link', { name: 'Export CSV' }).getAttribute('href');
    expect(href).toBeTruthy();
    const csv = await admin.request.get(href!);
    expect(csv.status()).toBe(200);
    expect(csv.headers()['content-type']).toContain('text/csv');
    const body = await csv.text();
    expect(body).toContain('a@paperline.com');
    expect(body).toContain('b@paperline.com');
  });

  test('student asha sees her result (score, rank, cohort) and the review with key and solution', async ({ browser }) => {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
    await login(page, STUDENTS[0].email, STUDENTS[0].password);
    await page.getByRole('link', { name: `View result for ${TITLE}` }).click();
    await expect(page.getByRole('heading', { name: TITLE, level: 1 })).toBeVisible();

    // asha: Beta correct +2; Prime {2,3} is the full correct set +4; Gravity 9.8 correct +4; the imported questions blank (0). Maximum 72 = delivered paper: pool draws 3 of 5, the optional section counts its best 2 of 3.
    await expect(page.locator('.stu-score-value')).toHaveText(/^10\s*\/\s*72$/);
    await expect(page.getByText('Rank', { exact: true }).locator('..')).toContainText('1 of 2');
    await expect(page.getByText('Participants', { exact: true }).locator('..')).toContainText('2');

    await page.getByRole('link', { name: 'Review questions and solutions' }).click();
    const card = page.getByRole('article').filter({ hasText: 'Which option is Beta' });
    await expect(card.getByRole('region', { name: 'Correct answer' })).toContainText('Beta');
    await expect(card.getByRole('region', { name: 'Your answer' })).toContainText('Beta');
    await expect(card.getByRole('region', { name: 'Solution' })).toContainText(SOLUTION);
    await expect(card).toContainText('+2');
    await page.context().close();
  });
});
