/**
 * Authoring V2 through the real UI: a threshold and a groups grading preset with their truth tables,
 * every question type (numerical with a significant-figures rule, MSQ with a maximum selection count),
 * settings v2 (retakes, ranking), the validation summary and publishing, export, save-as-template and
 * creating from it, mouse and keyboard dragging in the builder (including a passage group), bulk
 * move / pin / variant, node policies (pool, answer limit) and ZIP import.
 *
 * The API only arranges data that is not the subject of the test (for example a passage group).
 */
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { adminPage, apiCall, buildExam, localDateTimeInput, readZip, uniqueName } from './helpers';

const SAMPLE_ZIP = fileURLToPath(new URL('../../docs/samples/paperline-sample-exam.zip', import.meta.url));
const STAMP = Date.now().toString(36);
const TITLE = uniqueName('E2E authoring');
const TEMPLATE_NAME = `E2E template ${STAMP}`;

let admin: Page;

interface TreeItem { item_id: string; pin_position: boolean; variant_key: string; question: { id: string; title: string } }
interface TreeNode { id: string; title: string; settings: Record<string, unknown>; items: TreeItem[]; subsections: TreeNode[] }
const tree = (examId: string) => apiCall<{ sections: TreeNode[] }>(admin, 'GET', `/api/admin/exams/${examId}/tree`);
const titles = (node: TreeNode) => node.items.map((i) => i.question.title);

test.describe.serial('authoring V2', () => {
  test.beforeAll(async ({ browser }) => {
    admin = await adminPage(browser);
  });
  test.afterAll(async () => {
    await admin.context().close();
  });

  const editor = () => admin.getByRole('main', { name: 'Question editor' });
  const box = (name: string) => editor().getByRole('textbox', { name, exact: true });
  const grading = () => admin.getByRole('complementary', { name: 'Grading and details' });
  const savedIndicator = () => editor().getByRole('status').filter({ hasText: /Saved|Saving|Unsaved/ }).first();
  const adminNav = (name: string) => admin.getByRole('navigation', { name: 'Administration' }).getByRole('link', { name });
  const examId = () => /exams\/([0-9a-f-]+)\//.exec(admin.url())![1];

  // ------------------------------------------------------------------------------- presets

  test('preset with the threshold strategy shows its tiers and truth table before saving', async () => {
    const key = `e2e-threshold-${STAMP}`;
    await admin.goto('/admin/presets/new');
    await admin.getByLabel('Key').fill(key);
    await admin.getByLabel('Name').fill(`E2E threshold ${STAMP}`);
    await admin.getByLabel('Strategy', { exact: true }).selectOption({ label: 'MSQ - score tiers by correct options' });
    await expect(admin.getByRole('heading', { name: 'Marking strategy' })).toBeVisible();
    await expect(admin.getByRole('spinbutton', { name: 'Tier 1: minimum correct options' })).toBeVisible();
    await admin.getByRole('spinbutton', { name: 'Tier 1: minimum correct options' }).fill('2');
    await admin.getByRole('textbox', { name: 'Tier 1: score' }).fill('4');
    await admin.getByRole('button', { name: 'Add tier' }).click();
    await admin.getByRole('spinbutton', { name: 'Tier 2: minimum correct options' }).fill('1');
    await admin.getByRole('textbox', { name: 'Tier 2: score' }).fill('1');
    // Checks and the private truth table update before anything is saved.
    await expect(admin.getByRole('heading', { name: /^Checks/ })).toBeVisible();
    const table = admin.getByRole('table', { name: 'Score for each selection' });
    await expect(table).toBeVisible();
    await expect(table.getByRole('row', { name: /\(none\)/ })).toBeVisible();
    await expect(admin.getByRole('heading', { name: /What students see/ })).toBeVisible();
    await admin.getByRole('button', { name: 'Create preset (version 1)' }).click();
    await expect(admin).toHaveURL(new RegExp(`/admin/presets/${key}$`));
    const saved = await apiCall<{ versions: { strategy: string; params: { tiers: { min_correct: number; score: string }[] } }[] }>(admin, 'GET', `/api/admin/grading/presets/${key}`);
    expect(saved.versions[0].strategy).toBe('msq_threshold');
    expect(saved.versions[0].params.tiers.map((t) => [t.min_correct, t.score])).toEqual(expect.arrayContaining([[2, '4'], [1, '1']]));
  });

  test('preset with the groups strategy: groups of options, each scored on its own', async () => {
    const key = `e2e-groups-${STAMP}`;
    await admin.goto('/admin/presets/new');
    await admin.getByLabel('Key').fill(key);
    await admin.getByLabel('Name').fill(`E2E groups ${STAMP}`);
    await admin.getByLabel('Strategy', { exact: true }).selectOption({ label: 'MSQ - option groups' });
    await expect(admin.getByRole('textbox', { name: 'Group 1 name' })).toBeVisible();
    await admin.getByRole('textbox', { name: 'Group 1 name' }).fill('Statements one and two');
    await expect(admin.getByRole('table', { name: 'Score for each selection' })).toBeVisible();
    await expect(admin.getByText('Private: staff only').first()).toBeVisible();
    await admin.getByRole('button', { name: 'Create preset (version 1)' }).click();
    await expect(admin).toHaveURL(new RegExp(`/admin/presets/${key}$`));
    await expect(admin.getByRole('heading', { name: `E2E groups ${STAMP}`, level: 1 })).toBeVisible();
  });

  // ------------------------------------------------------------------------------- the paper: every question type

  test('create the examination and settings v2: window timing, three attempts, the highest counts for ranking', async () => {
    await admin.goto('/admin');
    await admin.getByRole('button', { name: 'New examination' }).click();
    await admin.getByLabel('Title').fill(TITLE);
    await admin.getByRole('button', { name: 'Create examination' }).click();
    await expect(admin).toHaveURL(/\/admin\/exams\/[0-9a-f-]+\/build/);

    await admin.getByRole('link', { name: 'Settings', exact: true }).click();
    await expect(admin.getByRole('group', { name: 'Timing' })).toBeVisible();
    await admin.getByLabel('Timing mode').selectOption('window');
    await admin.getByLabel('Duration (minutes)').fill('45');
    await admin.getByLabel('Opens at').fill(localDateTimeInput(new Date(Date.now() - 5 * 60_000)));
    await admin.getByLabel('Closes at').fill(localDateTimeInput(new Date(Date.now() + 2 * 24 * 3600_000)));
    await admin.getByLabel('Attempts per student').selectOption('limited');
    await admin.getByLabel('Maximum attempts').fill('3');
    await admin.getByLabel('Which attempt counts for ranking').selectOption('highest');
    await expect(admin.getByText('Unsaved changes')).toBeVisible();
    await admin.getByRole('button', { name: 'Save settings' }).click();
    await expect(admin.getByRole('status').filter({ hasText: /^Saved$/ })).toBeVisible();
    const exam = await apiCall<{ policies: { attempts: { max_attempts: number; ranking: string } } }>(admin, 'GET', `/api/admin/exams/${examId()}`);
    expect(exam.policies.attempts).toMatchObject({ max_attempts: 3, ranking: 'highest' });
  });

  async function openBuilder() {
    await adminNav('Examinations').click();
    await admin.getByRole('link', { name: TITLE, exact: true }).click();
    await expect(admin).toHaveURL(/\/build/);
  }
  async function addQuestion(typeLabel: RegExp, number: number) {
    if (number === 1) {
      await admin.getByRole('button', { name: 'Add a question' }).click();
    } else {
      await admin.getByRole('button', { name: 'Actions for Section 1' }).click();
      await admin.getByRole('menuitem', { name: 'Add new question' }).click();
    }
    await admin.getByRole('radio', { name: typeLabel }).check();
    await admin.getByRole('button', { name: 'Create question' }).click();
    await expect(editor().getByRole('heading', { name: new RegExp(`^Question ${number}\\b`) })).toBeVisible();
  }
  const settled = async () => {
    await expect(savedIndicator()).toHaveText('Saved');
    await expect(grading().getByText(/No problems found/)).toBeVisible();
  };

  test('question entry: single choice and multiple select with a maximum of two selections', async () => {
    await openBuilder();
    await addQuestion(/Single choice/, 1);
    await box('Title').fill('Capital of France');
    await box('Question text').fill('Which city is the capital of France?');
    for (const [l, text] of [['A', 'Rome'], ['B', 'Paris'], ['C', 'Madrid'], ['D', 'Berlin']]) await box(`Option ${l} content`).fill(text);
    await editor().getByRole('radio', { name: 'Option B is correct' }).check();
    await box('Detailed solution').fill('Paris (E2E-AUTH-MCQ).');
    await settled();

    await addQuestion(/Multiple select/, 2);
    await box('Title').fill('Pick two primes');
    await box('Question text').fill('Select at most two **prime** numbers.');
    for (const [l, text] of [['A', '2'], ['B', '4'], ['C', '3'], ['D', '9']]) await box(`Option ${l} content`).fill(text);
    await editor().getByRole('checkbox', { name: 'Option A is correct' }).check();
    await editor().getByRole('checkbox', { name: 'Option C is correct' }).check();
    await editor().getByLabel('Maximum selections').fill('2');
    await box('Detailed solution').fill('2 and 3 (E2E-AUTH-MSQ).');
    await settled();
    // A maximum that excludes the answer is explained to the author immediately.
    await editor().getByLabel('Maximum selections').fill('1');
    await expect(editor().getByText(/More options are marked correct \(2\) than the maximum allows/)).toBeVisible();
    await editor().getByLabel('Maximum selections').fill('2');
    await settled();
  });

  test('question entry: true/false, numerical with a significant-figures rule, short text', async () => {
    await addQuestion(/True \/ False/, 3);
    await box('Title').fill('Earth moons');
    await box('Question text').fill('The Earth has one natural satellite.');
    await editor().getByRole('radio', { name: 'True', exact: true }).check();
    await box('Detailed solution').fill('The Moon (E2E-AUTH-TF).');
    await settled();

    await addQuestion(/Numerical answer/, 4);
    await box('Title').fill('Pi to three figures');
    await box('Question text').fill('Give pi to three significant figures.');
    await editor().getByLabel('Accepted rule 1 rule type').selectOption('significant_figures');
    await editor().getByLabel('Accepted rule 1 value').fill('3.14159');
    await editor().getByLabel('Accepted rule 1 significant figures').fill('3');
    await expect(editor().getByTestId('precision-preview')).toContainText('Students must type exactly 3.14');
    await box('Detailed solution').fill('3.14 (E2E-AUTH-NUM).');
    await settled();
    const numericalId = (await tree(examId())).sections[0].items[3].question.id;
    const saved = await apiCall<{ answer_key: { accepted: { type: string; figures: number; value: string }[] } }>(admin, 'GET', `/api/admin/questions/${numericalId}`);
    expect(saved.answer_key.accepted[0]).toMatchObject({ type: 'significant_figures', figures: 3, value: '3.14159' });

    await addQuestion(/Short text/, 5);
    await box('Title').fill('Largest planet');
    await box('Question text').fill('Name the largest planet of the solar system.');
    await editor().getByRole('textbox', { name: 'Accepted answer 1', exact: true }).fill('Jupiter');
    await box('Detailed solution').fill('Jupiter (E2E-AUTH-TEXT).');
    await settled();
  });

  test('question entry: matching, ordering and multiple numerical fields', async () => {
    await addQuestion(/Matching/, 6);
    await box('Title').fill('Countries and capitals');
    await box('Question text').fill('Match each country with its capital.');
    const pairs = [['France', 'Paris'], ['Italy', 'Rome'], ['Spain', 'Madrid']];
    for (let i = 0; i < 3; i++) {
      await box(`Left item ${i + 1}`).fill(pairs[i][0]);
      await box(`Right item ${i + 1}`).fill(pairs[i][1]);
    }
    await box('Detailed solution').fill('Capitals (E2E-AUTH-MATCH).');
    await settled();

    await addQuestion(/Ordering/, 7);
    await box('Title').fill('Smallest to largest');
    await box('Question text').fill('Order the numbers from smallest to largest.');
    for (let i = 0; i < 3; i++) await box(`Item ${i + 1}`).fill(['1', '10', '100'][i]);
    await box('Detailed solution').fill('Ascending (E2E-AUTH-ORDER).');
    await settled();

    await addQuestion(/Multiple numerical fields/, 8);
    await box('Title').fill('Rectangle');
    await box('Question text').fill('A 3 by 4 rectangle: give its area and its perimeter.');
    await editor().getByLabel('Field 1 rule 1 value').fill('12');
    await editor().getByLabel('Field 2 rule 1 value').fill('14');
    await box('Detailed solution').fill('12 and 14 (E2E-AUTH-MULTI).');
    await settled();
    await expect(admin.getByRole('group', { name: 'Questions in Section 1' }).getByRole('treeitem')).toHaveCount(8);
  });

  test('summary shows the V2 checks, then publish', async () => {
    await admin.getByRole('link', { name: 'Summary', exact: true }).click();
    await expect(admin.getByRole('heading', { name: 'Totals' })).toBeVisible();
    await expect(admin.getByText('Delivered to each student')).toBeVisible();
    await expect(admin.getByRole('heading', { name: 'Checks' })).toBeVisible();
    await expect(admin.getByText('No problems found. The paper is ready to publish.')).toBeVisible();
    // New in V2: a per-question table with the marks range, the variant key, solution and verification state.
    const questions = admin.getByRole('table', { name: 'Every question on the paper' });
    for (const column of ['Min', 'Max', 'Variant', 'Solution', 'Verified']) await expect(questions.getByRole('columnheader', { name: column })).toBeVisible();
    await expect(questions.getByRole('row', { name: /Pi to three figures/ })).toContainText('verified');
    await expect(questions.getByRole('row')).toHaveCount(10); // header + the section row + eight questions
    await expect(admin.getByRole('link', { name: 'Export ZIP' })).toBeVisible();
    await admin.getByRole('button', { name: 'Publish', exact: true }).click();
    await admin.getByRole('dialog', { name: 'Publish this examination?' }).getByRole('button', { name: 'Publish' }).click();
    await expect(admin.getByText(/Published as version 1/)).toBeVisible();
  });

  test('export: the examination downloads as a valid ZIP that the importer accepts', async () => {
    const [download] = await Promise.all([admin.waitForEvent('download'), admin.getByRole('link', { name: 'Export ZIP' }).click()]);
    expect(download.suggestedFilename()).toMatch(/\.zip$/i);
    const bytes = fs.readFileSync((await download.path())!);
    expect(bytes.subarray(0, 2).toString('latin1')).toBe('PK');
    const files = readZip(bytes);
    const names = [...files.keys()];
    expect(names).toContain('exam.json');
    expect(names.filter((n) => n.endsWith('question.json'))).toHaveLength(8);
    const manifest = JSON.parse(files.get('exam.json')!.toString('utf8')) as { format: string; title: string; policies: { attempts?: { max_attempts: number; ranking: string } } };
    expect(manifest.format).toBe('paperline-exam');
    expect(manifest.title).toBe(TITLE);
    expect(manifest.policies.attempts).toMatchObject({ max_attempts: 3, ranking: 'highest' });
    const questionFiles = [...files.entries()].filter(([n]) => n.endsWith('question.json')).map(([, b]) => b.toString('utf8'));
    expect(questionFiles.some((t) => t.includes('significant_figures')), 'the significant-figures rule survives the export').toBe(true);
    expect(questionFiles.some((t) => t.includes('max_selections')), 'the selection limit survives the export').toBe(true);
    // The archive passes the importer's own validation.
    await adminNav('Imports').click();
    await admin.getByLabel('ZIP archive').setInputFiles({ name: 'e2e-export.zip', mimeType: 'application/zip', buffer: bytes });
    await expect(admin.getByRole('heading', { name: 'e2e-export.zip' })).toBeVisible();
    await expect(admin.getByText('The archive passed every check.')).toBeVisible();
  });

  // ------------------------------------------------------------------------------- templates

  test('save as template, then create a new examination from it', async () => {
    await openBuilder();
    await admin.getByRole('link', { name: 'Settings', exact: true }).click();
    await expect(admin.getByRole('button', { name: 'Save as template…' })).toBeEnabled();
    await admin.getByRole('button', { name: 'Save as template…' }).click();
    const dialog = admin.getByRole('dialog', { name: 'Save as template' });
    await dialog.getByLabel('Template name').fill(TEMPLATE_NAME);
    await dialog.getByLabel(/Description/).fill('Three attempts, highest counts.');
    await dialog.getByRole('button', { name: /^Save/ }).last().click();
    await expect(dialog).toHaveCount(0);

    await adminNav('Examinations').click();
    await admin.getByRole('button', { name: 'New examination' }).click();
    const fromTemplate = uniqueName('E2E from template');
    await admin.getByLabel('Title').fill(fromTemplate);
    await admin.getByRole('radio', { name: new RegExp(TEMPLATE_NAME) }).check();
    await admin.getByRole('button', { name: 'Create examination' }).click();
    await expect(admin).toHaveURL(/\/build/);
    const id = examId();
    const created = await apiCall<{ policies: { attempts: { max_attempts: number; ranking: string } }; template_key: string }>(admin, 'GET', `/api/admin/exams/${id}`);
    expect(created.policies.attempts).toMatchObject({ max_attempts: 3, ranking: 'highest' });
    expect(created.template_key).toMatch(/^user:/);
    const t = await tree(id);
    expect(t.sections.map((s) => s.title)).toEqual(['Section 1']);
    expect(t.sections[0].items).toHaveLength(0); // structure and policies only, no questions

    // Remove the template again so reruns against one database stay tidy.
    await adminNav('Examinations').click();
    await admin.getByRole('button', { name: 'New examination' }).click();
    await admin.getByRole('button', { name: `Delete template ${TEMPLATE_NAME}` }).click();
    await admin.getByRole('button', { name: 'Delete', exact: true }).click();
    await expect(admin.getByText(TEMPLATE_NAME)).toHaveCount(0);
    await admin.keyboard.press('Escape');
  });

  // ------------------------------------------------------------------------------- builder interaction

  let builderExam = '';

  test('arrange a paper with a passage group and open it in the builder', async () => {
    const built = await buildExam(admin, {
      title: uniqueName('E2E builder'),
      sections: [
        { title: 'Part A', questions: 0 },
        { title: 'Part B', questions: 0 },
      ],
      publish: false,
    });
    builderExam = built.id;
    const group = await apiCall<{ id: string }>(admin, 'POST', '/api/admin/groups', { title: 'E2E passage', content_md: 'A shared passage (E2E-PASSAGE).' });
    const add = async (sectionId: string, title: string, groupId?: string) => {
      await apiCall(admin, 'POST', `/api/admin/exams/${builderExam}/questions`, {
        node_id: sectionId, type: 'mcq', title, content_md: `${title} text`, preset: 'mcq-4-1',
        definition: { options: [{ id: 'a', content_md: 'A' }, { id: 'b', content_md: 'B' }] }, answer_key: { correct: ['b'] },
        solution_md: 'x', ...(groupId ? { group_id: groupId } : {}),
      });
    };
    const [a, b] = built.sections;
    for (const [title, g] of [['Alpha one'], ['Alpha two'], ['Passage one', group.id], ['Passage two', group.id], ['Alpha five']] as [string, string?][]) await add(a.id, title, g);
    for (const title of ['Beta one', 'Beta two', 'Beta three', 'Beta four']) await add(b.id, title);
    await admin.goto(`/admin/exams/${builderExam}/build`);
    const partA = admin.getByRole('group', { name: 'Questions in Part A' });
    await expect(partA.getByRole('treeitem')).toHaveCount(5);
    await expect(partA.getByRole('treeitem').filter({ hasText: 'passage' })).toHaveCount(2);
  });

  /** Drag the row's handle with the mouse in small steps (the sensor needs real pointer movement). */
  async function mouseDrag(handle: Locator, target: Locator, where: 'above' | 'below') {
    const h = (await handle.boundingBox())!;
    const t = (await target.boundingBox())!;
    const x = h.x + h.width / 2;
    const startY = h.y + h.height / 2;
    const endY = t.y + t.height / 2 + (where === 'below' ? 4 : -4); // just past the target's centre
    await admin.mouse.move(x, startY);
    await admin.mouse.down();
    await admin.mouse.move(x, startY + (endY > startY ? 10 : -10), { steps: 4 });
    await admin.mouse.move(x, endY, { steps: 25 });
    await admin.mouse.up();
  }
  const rowOf = (name: string) => admin.getByRole('group', { name: 'Questions in Part A' }).getByRole('treeitem').filter({ hasText: name });
  const handleOf = (name: string) => rowOf(name).getByRole('button', { name: /^Reorder question/ });
  const order = async (idx = 0) => titles((await tree(builderExam)).sections[idx]);

  test('mouse drag: move a question below its neighbour and the new order persists', async () => {
    await mouseDrag(handleOf('Alpha one'), rowOf('Alpha two'), 'below');
    await expect.poll(order, { timeout: 10_000 }).toEqual(['Alpha two', 'Alpha one', 'Passage one', 'Passage two', 'Alpha five']);
    await admin.reload();
    await expect(admin.getByRole('group', { name: 'Questions in Part A' }).getByRole('treeitem').first()).toContainText('Alpha two');
  });

  test('mouse drag across a passage group: the passage questions stay together', async () => {
    await mouseDrag(handleOf('Alpha two'), rowOf('Passage two'), 'below');
    await expect.poll(order, { timeout: 10_000 }).toEqual(['Alpha one', 'Passage one', 'Passage two', 'Alpha two', 'Alpha five']);
    const t = await order();
    expect(Math.abs(t.indexOf('Passage one') - t.indexOf('Passage two'))).toBe(1);
  });

  test('keyboard drag: space lifts, arrow moves, space drops, escape cancels', async () => {
    await handleOf('Alpha five').focus();
    await admin.keyboard.press('Space');
    await admin.keyboard.press('ArrowUp');
    await admin.keyboard.press('Space');
    await expect.poll(order, { timeout: 10_000 }).toEqual(['Alpha one', 'Passage one', 'Passage two', 'Alpha five', 'Alpha two']);
    await handleOf('Alpha five').focus();
    await admin.keyboard.press('Space');
    await admin.keyboard.press('ArrowUp');
    await admin.keyboard.press('Escape');
    expect(await order()).toEqual(['Alpha one', 'Passage one', 'Passage two', 'Alpha five', 'Alpha two']);
    await expect(admin.getByRole('group', { name: 'Questions in Part A' }).getByRole('treeitem').nth(3)).toContainText('Alpha five');
  });

  test('bulk selection: pin, set a variant key, unpin and move several questions at once', async () => {
    // Part A has 5 questions, so Part B starts at number 6.
    for (const n of [6, 7]) await admin.getByRole('checkbox', { name: `Select question ${n}` }).click();
    const bulk = admin.getByRole('region', { name: 'Bulk actions' });
    await expect(bulk).toContainText('2 selected');
    await bulk.getByRole('button', { name: 'Pin', exact: true }).click();
    await expect.poll(async () => (await tree(builderExam)).sections[1].items.filter((i) => i.pin_position).length).toBe(2);
    await bulk.getByLabel('Variant key for the selected questions').fill('e2e-variant');
    await bulk.getByRole('button', { name: 'Set variant' }).click();
    await expect.poll(async () => (await tree(builderExam)).sections[1].items.filter((i) => i.variant_key === 'e2e-variant').length).toBe(2);
    await expect(admin.getByRole('group', { name: 'Questions in Part B' }).getByText('var e2e-variant').first()).toBeVisible();
    await bulk.getByRole('button', { name: 'Unpin' }).click();
    await expect.poll(async () => (await tree(builderExam)).sections[1].items.filter((i) => i.pin_position).length).toBe(0);
    await bulk.locator('form').getByRole('button', { name: 'Clear' }).click(); // clear the variant key of the selection
    await expect.poll(async () => (await tree(builderExam)).sections[1].items.filter((i) => i.variant_key).length).toBe(0);
    await bulk.getByLabel('Move selected questions to').selectOption({ label: 'Part A' });
    await expect.poll(async () => titles((await tree(builderExam)).sections[0]).length).toBe(7);
    const t = await tree(builderExam);
    expect(titles(t.sections[0]).slice(-2)).toEqual(['Beta one', 'Beta two']);
    expect(titles(t.sections[1])).toEqual(['Beta three', 'Beta four']);
  });

  test('node policies: a pool and an answer limit are edited on Part B and show as chips', async () => {
    await admin.reload();
    await admin.getByRole('button', { name: 'Actions for Part B' }).click();
    await admin.getByRole('menuitem', { name: 'Section settings…' }).click();
    const dialog = admin.getByRole('dialog', { name: 'Section settings' });
    await dialog.getByLabel('Draw from a pool').check();
    await dialog.getByLabel('Questions to draw').fill('1');
    await dialog.getByLabel('Limit answers').check();
    await dialog.getByLabel('Count', { exact: true }).fill('1');
    await dialog.getByLabel('Limit mode').selectOption('limit');
    await dialog.getByLabel('Question order').selectOption('off');
    await dialog.getByRole('button', { name: 'Save' }).click();
    await expect(dialog).toHaveCount(0);
    const settings = (await tree(builderExam)).sections[1].settings;
    expect(settings).toMatchObject({ pool: { draw: 1 }, response_limit: { count: 1, mode: 'limit' }, shuffle: false });
    await expect(admin.getByRole('list', { name: 'Policies of Part B' })).toBeVisible();
    // An invalid policy is explained instead of saved.
    await admin.getByRole('button', { name: 'Actions for Part B' }).click();
    await admin.getByRole('menuitem', { name: 'Section settings…' }).click();
    const again = admin.getByRole('dialog', { name: 'Section settings' });
    await again.getByLabel('Questions to draw').fill('0');
    await again.getByRole('button', { name: 'Save' }).click();
    await expect(again.getByRole('alert').first()).toBeVisible();
    await again.getByRole('button', { name: 'Cancel' }).click();
    await admin.getByRole('link', { name: 'Summary', exact: true }).click();
    await expect(admin.getByRole('heading', { name: 'Checks' })).toBeVisible();
    await expect(admin.getByText(/0 errors/)).toBeVisible();
  });

  // ------------------------------------------------------------------------------- ZIP import

  test('ZIP import creates a draft with pool, optional section and variants carried over', async () => {
    await adminNav('Imports').click();
    await admin.getByLabel('ZIP archive').setInputFiles(SAMPLE_ZIP);
    await expect(admin.getByRole('heading', { name: 'paperline-sample-exam.zip' })).toBeVisible();
    await expect(admin.getByText('The archive passed every check.')).toBeVisible();
    await admin.getByRole('radio', { name: 'Create a new draft examination' }).check();
    if (await admin.getByRole('heading', { name: /Duplicate questions/ }).isVisible()) {
      await admin.getByRole('button', { name: 'Import as a copy' }).click();
    }
    if (await admin.getByRole('heading', { name: /Grading preset conflicts/ }).isVisible()) {
      for (const radio of await admin.getByRole('radio', { name: /Use the library preset/ }).all()) await radio.check();
    }
    await admin.getByRole('button', { name: 'Commit: create draft examination' }).click();
    await expect(admin.getByRole('heading', { name: 'Draft examination created' })).toBeVisible();
    await admin.getByRole('link', { name: 'Open in the builder' }).click();
    await expect(admin).toHaveURL(/\/build/);
    const imported = await tree(examId());
    const pool = imported.sections.find((s) => s.title.startsWith('Pool'))!;
    expect(pool.settings).toMatchObject({ pool: { draw: 3 } });
    expect(pool.items.some((i) => i.pin_position)).toBe(true);
    expect(pool.items.some((i) => i.variant_key === 'pool-multiplication')).toBe(true);
    const optional = imported.sections.find((s) => s.title.startsWith('Optional'))!;
    expect(optional.settings).toMatchObject({ response_limit: { count: 2, mode: 'limit' }, question_timer_seconds: 120 });
    await expect(admin.getByRole('list', { name: /Policies of Optional/ })).toBeVisible();
    // The importer marks AI-converted questions as needing review; the summary lists them as warnings.
    await admin.getByRole('link', { name: 'Summary', exact: true }).click();
    await expect(admin.getByText(/question\(s\) have not been verified/)).toBeVisible();
    await expect(admin.getByText('Questions not marked verified', { exact: false }).first()).toBeVisible();
  });
});
