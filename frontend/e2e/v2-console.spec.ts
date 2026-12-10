/**
 * Console V2 through the real UI: optional section choice, response limits, question timers,
 * read-only revisit, pools, shuffled options graded by id, the exact deadline, offline recovery,
 * two-window takeover, invigilator pause / deadline adjustment / announcements and the calculator memory keys.
 * The API only arranges data (exams, attempts) and checks what the server holds.
 */
import { expect, test } from '@playwright/test';
import { STUDENTS } from './env';
import {
  adminPage,
  apiCall,
  buildExam,
  countdownSeconds,
  expectApiError,
  login,
  openConsole,
  paletteButton,
  startAttempt,
  submitAttemptApi,
  uniqueName,
  userPage,
  writeAnswer,
} from './helpers';

const BETA = /Beta/;

test('optional sections: the student chooses K, the choice is final and the rest disappears', async ({ browser }) => {
  const admin = await adminPage(browser);
  const exam = await buildExam(admin, {
    title: uniqueName('E2E choice'),
    sections: [
      { title: 'Core', questions: 1 },
      { title: 'Option X', questions: 2 },
      { title: 'Option Y', questions: 2 },
      { title: 'Option Z', questions: 1 },
    ],
    publish: false,
  });
  const optional = exam.sections.slice(1).map((s) => s.id);
  await apiCall(admin, 'PATCH', `/api/admin/exams/${exam.id}`, { policies: { section_choice: { choose: 2, section_ids: optional } } });
  await apiCall(admin, 'POST', `/api/admin/exams/${exam.id}/publish`);

  const student = await userPage(browser, STUDENTS[0].email);
  const { attemptId, token } = await startAttempt(student, exam.id);
  await openConsole(student, attemptId, token).catch(() => undefined);
  await expect(student.getByRole('heading', { name: 'Choose your sections' })).toBeVisible();
  await expect(student.getByText('Choose 2', { exact: true })).toBeVisible();

  // Exactly K must be chosen: the confirm button stays disabled until then.
  const choose = student.getByRole('button', { name: 'Choose 2 sections' });
  await expect(choose).toBeDisabled();
  await student.getByRole('checkbox', { name: /Option X/ }).check();
  await expect(student.getByText('1 of 2 chosen')).toBeVisible();
  await expect(choose).toBeDisabled();
  await student.getByRole('checkbox', { name: /Option Z/ }).check();
  await expect(student.getByText('2 of 2 chosen')).toBeVisible();
  await choose.click();
  const dialog = student.getByRole('dialog', { name: 'Confirm your sections' });
  await expect(dialog).toContainText('This cannot be undone');
  await dialog.getByRole('button', { name: 'Confirm — this is final' }).click();

  await expect(student.getByRole('button', { name: 'Submit test' })).toBeVisible();
  await expect(student.getByRole('heading', { name: 'Choose your sections' })).toHaveCount(0);
  // Core (1) + X (2) + Z (1) = 4 questions; Option Y is gone from the paper.
  await student.getByRole('button', { name: 'All sections' }).click();
  await expect(paletteButton(student, 4)).toBeVisible();
  await expect(paletteButton(student, 5)).toHaveCount(0);
  await expect(student.getByRole('complementary', { name: /Question palette/ })).not.toContainText('Option Y');

  // Final on the server too: another selection is refused, the same one is a harmless retry.
  const call = (ids: string[]) =>
    apiCall(student, 'POST', `/api/student/attempts/${attemptId}/select-sections`, { section_ids: ids }, { 'X-Attempt-Session': token });
  await expectApiError(call([optional[0], optional[1]]), 409, 'selection_final');
  await call([optional[0], optional[2]]);
});

test('response limit: the next answer is refused in the console and by the server, clearing frees a slot', async ({ browser }) => {
  const admin = await adminPage(browser);
  const exam = await buildExam(admin, {
    title: uniqueName('E2E limit'),
    sections: [{ title: 'Pick two', questions: 4, settings: { response_limit: { count: 2, mode: 'limit' } } }],
  });
  const student = await userPage(browser, STUDENTS[1].email);
  const { attemptId, token } = await startAttempt(student, exam.id);
  await openConsole(student, attemptId, token);

  const chip = student.locator('.cbt-limitchip');
  await expect(chip).toHaveText('Answered 0 of at most 2 in this section');
  for (const n of [1, 2]) {
    await student.getByRole('radio', { name: BETA }).check();
    await expect(student.getByText('Saved', { exact: true })).toBeVisible();
    await student.getByRole('button', { name: 'Save and go to next question' }).click();
    await expect(student.getByRole('heading', { name: `Question ${n + 1}`, level: 2 })).toBeVisible();
  }
  await expect(chip).toHaveText('Answered 2 of at most 2 in this section');
  // Question 3: readable, but the inputs are locked and the reason is explained.
  await expect(student.getByRole('note').filter({ hasText: /most that may be answered/ })).toBeVisible();
  await expect(student.getByRole('radio', { name: BETA })).toBeDisabled();
  await expectApiError(writeAnswer(student, attemptId, token, exam.questionIds[2], { payload: { selected: 'b' } }), 409, 'response_limit_reached');

  // Clearing one of the earlier answers frees the slot.
  await paletteButton(student, 1).click();
  await student.getByRole('button', { name: 'Clear response' }).click();
  await expect(chip).toHaveText('Answered 1 of at most 2 in this section');
  await paletteButton(student, 3).click();
  await expect(student.getByRole('radio', { name: BETA })).toBeEnabled();
  await student.getByRole('radio', { name: BETA }).check();
  await expect(student.getByText('Saved', { exact: true })).toBeVisible();
  await expect(chip).toHaveText('Answered 2 of at most 2 in this section');
});

test('question timer: counts down, expires, the question is locked but still readable', async ({ browser }) => {
  const admin = await adminPage(browser);
  const exam = await buildExam(admin, {
    title: uniqueName('E2E qtimer'),
    settings: { policies: { question_timer_seconds: 10 } },
    sections: [{ title: 'Timed', questions: 2 }],
  });
  const student = await userPage(browser, STUDENTS[2].email);
  const { attemptId, token } = await startAttempt(student, exam.id);
  await openConsole(student, attemptId, token);

  const timer = student.getByRole('timer', { name: /Time left for this question/ });
  await expect(timer).toBeVisible();
  // When the open question's time ends the console says so and moves on to the next question by itself.
  await expect(student.getByText(/Time for this question is over\. Moving to the next question\./)).toBeVisible({ timeout: 30_000 });
  await expect(student.getByRole('heading', { name: 'Question 2', level: 2 })).toBeVisible();
  // The next question has its own fresh timer: it can still be answered.
  await expect(timer).toBeVisible();
  await expect(student.getByRole('radio', { name: BETA })).toBeEnabled();
  await student.getByRole('radio', { name: BETA }).check();
  await expect(student.getByText('Saved', { exact: true })).toBeVisible();

  // The expired question stays readable but can no longer be answered, in the console and on the server.
  await student.getByRole('button', { name: 'Back to previous question' }).click();
  await expect(student.getByRole('heading', { name: 'Question 1', level: 2 })).toBeVisible();
  await expect(student.getByRole('timer', { name: 'Question time is over' })).toBeVisible();
  await expect(student.getByRole('radio', { name: BETA })).toBeDisabled();
  await expect(student.getByRole('note').filter({ hasText: /time for this question has ended/ })).toBeVisible();
  await expectApiError(writeAnswer(student, attemptId, token, exam.questionIds[0], { payload: { selected: 'b' } }), 403, 'question_time_expired');
});

test('read-only revisit: a question that was left can be read but not changed', async ({ browser }) => {
  const admin = await adminPage(browser);
  const exam = await buildExam(admin, {
    title: uniqueName('E2E readonly'),
    sections: [{ title: 'Once only', questions: 2, settings: { read_only_revisit: true } }],
  });
  const student = await userPage(browser, STUDENTS[0].email);
  const { attemptId, token } = await startAttempt(student, exam.id);
  await openConsole(student, attemptId, token);

  await student.getByRole('radio', { name: BETA }).check();
  await expect(student.getByText('Saved', { exact: true })).toBeVisible();
  await student.getByRole('button', { name: 'Save and go to next question' }).click();
  await expect(student.getByRole('heading', { name: 'Question 2', level: 2 })).toBeVisible();
  await student.getByRole('button', { name: 'Back to previous question' }).click();
  await expect(student.getByRole('heading', { name: 'Question 1', level: 2 })).toBeVisible();
  await expect(student.getByRole('note').filter({ hasText: /view-only/ })).toBeVisible();
  await expect(student.getByRole('radio', { name: BETA })).toBeDisabled();
  await expect(student.getByRole('radio', { name: BETA })).toBeChecked(); // still shows what was answered
  await expect(student.getByRole('button', { name: 'Clear response' })).toBeDisabled();
  // Navigation reaches the server asynchronously; the rule applies once it has recorded that the question was left.
  await expect
    .poll(async () => (await apiCall<{ nav: { read_only_question_keys: string[] } }>(student, 'GET', `/api/student/attempts/${attemptId}`)).nav.read_only_question_keys, { timeout: 15_000 })
    .toContain(exam.questionIds[0]);
  await expectApiError(writeAnswer(student, attemptId, token, exam.questionIds[0], { payload: { selected: 'a' }, base_revision: 1 }), 403, 'read_only_revisit');
});

test('pool: each student receives the drawn number of questions, pinned ones always', async ({ browser }) => {
  const admin = await adminPage(browser);
  const exam = await buildExam(admin, {
    title: uniqueName('E2E pool'),
    sections: [{ title: 'Drawn', questions: 6, settings: { pool: { draw: 2 } } }],
    publish: false,
  });
  // Pin the first question so it is in every student's paper.
  const tree = await apiCall<{ sections: { items: { item_id: string }[] }[] }>(admin, 'GET', `/api/admin/exams/${exam.id}/tree`);
  await apiCall(admin, 'POST', `/api/admin/exams/${exam.id}/items/bulk`, { item_ids: [tree.sections[0].items[0].item_id], action: 'pin' });
  await apiCall(admin, 'POST', `/api/admin/exams/${exam.id}/publish`);

  const student = await userPage(browser, STUDENTS[1].email);
  // The pre-start page already states what is delivered (2 of the 6 in the bank).
  await student.goto(`/exams/${exam.id}`);
  await expect(student.getByText(/\b2 questions?\b/).first()).toBeVisible();
  const { attemptId, token } = await startAttempt(student, exam.id);
  await openConsole(student, attemptId, token);
  await expect(paletteButton(student, 2)).toBeVisible();
  await expect(paletteButton(student, 3)).toHaveCount(0);
  await expect(student.getByRole('heading', { name: new RegExp('Q1\\b') })).toHaveCount(0); // headings are "Question N"
  await expect(student.getByText(/Q1: which option/)).toBeVisible(); // the pinned question comes first (unshuffled)
  const state = await apiCall<{ paper: { questions: Record<string, unknown> } }>(student, 'GET', `/api/student/attempts/${attemptId}`);
  expect(Object.keys(state.paper.questions)).toHaveLength(2);
  expect(Object.keys(state.paper.questions)).toContain(exam.questionIds[0]);
  // An undelivered question does not exist for this attempt.
  const missing = exam.questionIds.find((id) => !(id in state.paper.questions))!;
  await expectApiError(writeAnswer(student, attemptId, token, missing, { payload: { selected: 'b' } }), 404);
});

test('shuffled options are graded by option id, not by position', async ({ browser }) => {
  const admin = await adminPage(browser);
  const exam = await buildExam(admin, {
    title: uniqueName('E2E shuffle'),
    settings: { policies: { shuffle: { options: true, questions: false, sections: false, subsections: false } } },
    sections: [{ title: 'Shuffled', questions: 3 }],
  });
  const student = await userPage(browser, STUDENTS[2].email);
  const { attemptId, token } = await startAttempt(student, exam.id);
  await openConsole(student, attemptId, token);
  const positions: string[] = [];
  for (let n = 1; n <= 3; n++) {
    const labels = await student.getByRole('radio').evaluateAll((els) => els.map((e) => (e.closest('label')?.textContent ?? '').trim()));
    positions.push(labels.join('|'));
    await student.getByRole('radio', { name: BETA }).check(); // chosen by its text, wherever it is shown
    await expect(student.getByText('Saved', { exact: true })).toBeVisible();
    if (n < 3) await student.getByRole('button', { name: 'Save and go to next question' }).click();
  }
  expect(positions.every((p) => /Alpha/.test(p) && /Beta/.test(p) && /Gamma/.test(p))).toBe(true);
  // What the server stored is the option *id*, regardless of the order shown.
  const state = await apiCall<{ responses: Record<string, { payload: { selected: string | string[] } }> }>(student, 'GET', `/api/student/attempts/${attemptId}`);
  for (const id of exam.questionIds) expect([state.responses[id].payload.selected].flat()).toEqual(['b']);
  await submitAttemptApi(student, attemptId, token);
  const results = await apiCall<{ rows: { score: { exact: string }; max_score: { exact: string } }[] }>(admin, 'GET', `/api/admin/exams/${exam.id}/results`);
  expect(results.rows[0].score.exact).toBe(results.rows[0].max_score.exact);
  expect(results.rows[0].score.exact).not.toBe('0');
});

test('exact deadline: a write just before is kept, one just after is refused and the attempt is finalised', async ({ browser }) => {
  const admin = await adminPage(browser);
  const exam = await buildExam(admin, {
    title: uniqueName('E2E boundary'),
    settings: { timing_mode: 'individual', duration_seconds: 60 },
    sections: [{ title: 'Quick', questions: 2 }],
  });
  const student = await userPage(browser, STUDENTS[0].email);
  const { attemptId, token } = await startAttempt(student, exam.id);
  // The shortest authorable duration is one minute; the administrator shortens this one attempt to ~10 s.
  await apiCall(admin, 'POST', `/api/admin/attempts/${attemptId}/adjust-deadline`, { extra_seconds: -50, reason: 'e2e boundary test' });
  const clock = await apiCall<{ deadline_at: string; server_now: string }>(student, 'GET', `/api/student/attempts/${attemptId}/clock`);
  const deadline = new Date(clock.deadline_at).getTime();
  const offset = new Date(clock.server_now).getTime() - Date.now(); // server minus local time

  await writeAnswer(student, attemptId, token, exam.questionIds[0], { payload: { selected: 'b' } });
  const wait = deadline - (Date.now() + offset) + 400; // 400 ms past the server deadline
  await student.waitForTimeout(Math.max(0, wait));
  await expectApiError(writeAnswer(student, attemptId, token, exam.questionIds[1], { payload: { selected: 'b' } }), 409);

  const receipt = await apiCall<{ reason: string; answered: number }>(student, 'GET', `/api/student/attempts/${attemptId}/receipt`);
  expect(receipt.reason).toBe('expired');
  expect(receipt.answered).toBe(1); // only the write made before the deadline counts
  const state = await apiCall<{ attempt: { status: string } }>(student, 'GET', `/api/student/attempts/${attemptId}`);
  expect(state.attempt.status).toBe('submitted');
});

test('connection recovery: offline edits are queued as unsynced and saved when the connection returns', async ({ browser }) => {
  const admin = await adminPage(browser);
  const exam = await buildExam(admin, { title: uniqueName('E2E offline'), sections: [{ title: 'Net', questions: 2 }] });
  const student = await userPage(browser, STUDENTS[1].email);
  const { attemptId, token } = await startAttempt(student, exam.id);
  await openConsole(student, attemptId, token);

  await student.context().setOffline(true);
  await student.getByRole('radio', { name: BETA }).check();
  const status = student.locator('.cbt-save');
  await expect(status).toContainText(/Offline|Failed/, { timeout: 20_000 });
  await expect(status).toContainText(/1 unsynced|retry/);
  await expect(paletteButton(student, 1)).toHaveAccessibleName(/not yet saved/i);
  // The answer is still selected locally and nothing reached the server.
  await expect(student.getByRole('radio', { name: BETA })).toBeChecked();

  await student.context().setOffline(false);
  const retry = student.getByRole('button', { name: 'Retry' });
  if (await retry.isVisible().catch(() => false)) await retry.click();
  await expect(student.getByText('Saved', { exact: true })).toBeVisible({ timeout: 30_000 });
  const state = await apiCall<{ responses: Record<string, { payload: { selected: string | string[] } | null }> }>(student, 'GET', `/api/student/attempts/${attemptId}`);
  expect([state.responses[exam.questionIds[0]].payload?.selected].flat()).toEqual(['b']);
});

test('two windows: taking over moves the attempt and the first window stops saving', async ({ browser }) => {
  const admin = await adminPage(browser);
  const exam = await buildExam(admin, { title: uniqueName('E2E takeover'), sections: [{ title: 'One', questions: 2 }] });
  const first = await userPage(browser, STUDENTS[2].email);
  await first.goto(`/exams/${exam.id}`);
  await first.getByRole('checkbox', { name: /I have read these instructions/ }).check();
  await first.getByRole('button', { name: 'Start examination' }).click();
  await expect(first.getByRole('button', { name: 'Submit test' })).toBeVisible();
  const attemptId = /attempt\/([0-9a-f-]+)/.exec(first.url())![1];
  await first.getByRole('radio', { name: BETA }).check();
  await expect(first.getByText('Saved', { exact: true })).toBeVisible();

  // A second browser (no session token) resumes: the server asks before moving the attempt.
  const second = await userPage(browser, STUDENTS[2].email);
  await second.goto(`/exams/${exam.id}`);
  await second.getByRole('button', { name: 'Resume attempt' }).click();
  await expect(second.getByText('This attempt is open in another window or device.')).toBeVisible();
  await second.getByRole('button', { name: 'Continue here' }).click();
  await expect(second).toHaveURL(new RegExp(`/attempt/${attemptId}`));
  await expect(second.getByRole('button', { name: 'Submit test' })).toBeVisible();
  await expect(second.getByRole('radio', { name: BETA }).first()).toBeChecked();

  // The first window learns about it by itself (its next heartbeat or save is refused) and offers to take the attempt back.
  const lost = first.getByRole('dialog', { name: 'This attempt is open in another window or device' });
  await expect(lost).toBeVisible({ timeout: 45_000 });
  const state = await apiCall<{ responses: Record<string, { payload: unknown }> }>(second, 'GET', `/api/student/attempts/${attemptId}`);
  expect(state.responses[exam.questionIds[0]].payload).not.toBeNull(); // nothing was lost by the move
  await lost.getByRole('button', { name: 'Take over here' }).click();
  await expect(lost).toHaveCount(0);
  // Now the second window is the stale one.
  await expect(second.getByRole('dialog', { name: 'This attempt is open in another window or device' })).toBeVisible({ timeout: 45_000 });
});

test('invigilator tools: pause freezes the console, resume and an adjustment move the deadline, announcements arrive', async ({ browser }) => {
  const admin = await adminPage(browser);
  const exam = await buildExam(admin, {
    title: uniqueName('E2E invigilate'),
    settings: { duration_seconds: 1200 },
    sections: [{ title: 'Live', questions: 2 }],
  });
  const student = await userPage(browser, STUDENTS[0].email);
  const { attemptId, token } = await startAttempt(student, exam.id);
  await openConsole(student, attemptId, token);
  await student.getByRole('radio', { name: BETA }).check();
  await expect(student.getByText('Saved', { exact: true })).toBeVisible();

  await admin.goto(`/admin/exams/${exam.id}/monitor`);
  const row = admin.getByRole('table', { name: 'Attempts' }).getByRole('row', { name: /Student A/ });
  await expect(row).toBeVisible();

  // --- announcement (shown at the student's next heartbeat)
  await admin.getByText('Announcements', { exact: true }).click();
  await admin.getByLabel(/Message to every student/).fill('Water is available at the back of the room.');
  await admin.getByRole('button', { name: 'Send announcement' }).click();
  await expect(admin.getByText('Sent.')).toBeVisible();
  const bar = student.getByRole('alert').filter({ hasText: 'Water is available at the back of the room.' });
  await expect(bar).toBeVisible({ timeout: 40_000 });
  await bar.getByRole('button', { name: 'Dismiss announcement' }).click();
  await expect(bar).toHaveCount(0);
  await student.getByRole('button', { name: /Messages from the invigilator/ }).click();
  await expect(student.getByRole('dialog', { name: 'Messages from the invigilator' })).toContainText('Water is available');
  await student.getByRole('button', { name: 'Back to the exam' }).click();

  // --- pause
  await admin.getByRole('button', { name: 'Pause Student A' }).click();
  await admin.getByLabel(/Reason/).fill('Fire alarm test');
  await admin.getByRole('button', { name: 'Pause clock' }).click();
  await expect(row.getByText('Paused', { exact: true })).toBeVisible();
  const overlay = student.getByRole('dialog', { name: 'Paused by the invigilator' });
  await expect(overlay).toBeVisible({ timeout: 40_000 });
  await expect(student.getByRole('timer').first()).toHaveAccessibleName(/paused/);
  const frozen = await countdownSeconds(student);
  await student.waitForTimeout(2500);
  expect(await countdownSeconds(student)).toBe(frozen);
  await expectApiError(writeAnswer(student, attemptId, token, exam.questionIds[0], { payload: { selected: 'a' } }), 409, 'attempt_paused');

  // --- resume (the deadline moves later by the paused time)
  const before = await apiCall<{ deadline_at: string }>(admin, 'GET', `/api/admin/attempts/${attemptId}/timing`);
  await admin.getByRole('button', { name: 'Resume Student A' }).click();
  await admin.getByRole('button', { name: 'Resume clock' }).click();
  await expect(overlay).toHaveCount(0, { timeout: 30_000 });
  const after = await apiCall<{ deadline_at: string; paused_total_seconds: number }>(admin, 'GET', `/api/admin/attempts/${attemptId}/timing`);
  expect(new Date(after.deadline_at).getTime()).toBeGreaterThan(new Date(before.deadline_at).getTime());
  expect(after.paused_total_seconds).toBeGreaterThan(0);

  // --- adjust deadline by +10 minutes: the console countdown follows
  const left = await countdownSeconds(student);
  await admin.getByRole('button', { name: 'Adjust deadline of Student A' }).click();
  await admin.getByLabel('Minutes', { exact: true }).fill('10');
  await admin.getByRole('button', { name: 'Set deadline' }).click();
  await expect(admin.getByText(/deadline is now/)).toBeVisible();
  await expect.poll(async () => countdownSeconds(student), { timeout: 40_000 }).toBeGreaterThan(left + 500);
});

test('calculator memory keys: M+, M-, MR, MC through the buttons', async ({ browser }) => {
  const admin = await adminPage(browser);
  const exam = await buildExam(admin, {
    title: uniqueName('E2E calc'),
    settings: { policies: { calculator: 'scientific' } },
    sections: [{ title: 'Calc', questions: 1 }],
  });
  const student = await userPage(browser, STUDENTS[1].email);
  const { attemptId, token } = await startAttempt(student, exam.id);
  await openConsole(student, attemptId, token);
  await student.getByRole('button', { name: 'Scientific calculator' }).click();
  const calc = student.getByRole('dialog', { name: 'Scientific calculator' });
  const press = async (...labels: string[]) => {
    for (const l of labels) await calc.getByRole('button', { name: l, exact: true }).click();
  };
  const expr = calc.getByLabel('Calculator expression');

  await press('7', 'Memory add'); // M = 7
  await expect(calc).toContainText('· M');
  await press('Clear all', '2', 'Memory add'); // M = 9
  await press('Clear all', '4', 'Memory subtract'); // M = 5
  await press('Clear all', 'Memory recall');
  await expect(expr).toHaveValue('5');
  await press('Add', '1', '0', 'Equals');
  await expect(calc.getByRole('status')).toHaveText('15');
  await press('Memory clear');
  await expect(calc).not.toContainText('· M');
  await press('Clear all', 'Memory recall');
  await expect(expr).toHaveValue('0');
  // Escape closes the calculator without trapping focus.
  await expr.press('Escape');
  await expect(calc).toHaveCount(0);
  await expect(student.getByRole('button', { name: 'Submit test' })).toBeVisible();
});
