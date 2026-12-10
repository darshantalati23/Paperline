/**
 * Timing modes through the real console: server-authoritative countdowns,
 * start windows, automatic submission at expiry and a sectional examination.
 */
import { expect, test } from '@playwright/test';
import { ADMIN, STUDENTS } from './env';
import {
  apiCall,
  countdownSeconds,
  createPublishedExam,
  isoFromNow,
  login,
  openConsole,
  startAttempt,
  uniqueName,
  adminExamId,
} from './helpers';

test('global synchronised exam: start window, shared deadline and auto-submit at expiry', async ({ browser }) => {
  const admin = await (await browser.newContext()).newPage();
  await login(admin, ADMIN.email, ADMIN.password);
  const opensAt = isoFromNow(15); // logins take ~2 s each (password hashing), so leave room before the start
  const examId = await createPublishedExam(admin, {
    title: uniqueName('E2E global'),
    settings: { timing_mode: 'global', opens_at: opensAt, duration_seconds: 60, late_entry_seconds: 30 },
  });

  const student = await (await browser.newContext()).newPage();
  await login(student, STUDENTS[0].email, STUDENTS[0].password);

  // Before the synchronised start the server refuses.
  await expect(startAttempt(student, examId)).rejects.toThrow(/not_open_yet/);
  await student.waitForTimeout(Math.max(0, new Date(opensAt).getTime() - Date.now()) + 500);

  const { attemptId, token } = await startAttempt(student, examId);
  const clock = await apiCall<{ deadline_at: string }>(student, 'GET', `/api/student/attempts/${attemptId}/clock`);
  // Everyone shares one deadline: opens_at + duration, regardless of when they started.
  expect(new Date(clock.deadline_at).getTime()).toBe(new Date(opensAt).getTime() + 60_000);

  await openConsole(student, attemptId, token);
  const first = await countdownSeconds(student);
  expect(first).toBeLessThanOrEqual(60);
  expect(first).toBeGreaterThan(30);
  await student.getByRole('radio', { name: /Beta/ }).first().check();
  await expect(student.getByText('Saved', { exact: true })).toBeVisible();

  // Let the time run out: the console submits and lands on the receipt.
  await student.waitForURL(`**/attempt/${attemptId}/receipt`, { timeout: 90_000 });
  const receipt = await apiCall<{ reason: string; answered_count?: number }>(
    student,
    'GET',
    `/api/student/attempts/${attemptId}/receipt`,
  );
  expect(JSON.stringify(receipt)).toMatch(/expired|manual/);
  // A late write is rejected by the server.
  await expect(
    apiCall(student, 'PUT', `/api/student/attempts/${attemptId}/responses/none`, { payload: null, base_revision: 0, op_id: 'late' }, {
      'X-Attempt-Session': token,
    }),
  ).rejects.toThrow(/409|404/);
});

test('individual countdown: deadline is start + duration and survives a refresh', async ({ browser }) => {
  const admin = await (await browser.newContext()).newPage();
  await login(admin, ADMIN.email, ADMIN.password);
  const examId = await createPublishedExam(admin, {
    title: uniqueName('E2E individual'),
    settings: { timing_mode: 'individual', duration_seconds: 300, opens_at: isoFromNow(-60), latest_start_at: isoFromNow(3600) },
  });
  const student = await (await browser.newContext()).newPage();
  await login(student, STUDENTS[1].email, STUDENTS[1].password);
  const before = Date.now();
  const { attemptId, token } = await startAttempt(student, examId);
  const clock = await apiCall<{ deadline_at: string }>(student, 'GET', `/api/student/attempts/${attemptId}/clock`);
  const deadline = new Date(clock.deadline_at).getTime();
  expect(deadline - before).toBeGreaterThan(295_000);
  expect(deadline - before).toBeLessThan(310_000);

  await openConsole(student, attemptId, token);
  await student.getByRole('radio', { name: /Gamma/ }).first().check();
  await expect(student.getByText('Saved', { exact: true })).toBeVisible();
  const shown = await countdownSeconds(student);
  await student.reload();
  await expect(student.getByRole('button', { name: 'Submit test' })).toBeVisible();
  // The timer continued from the server deadline instead of restarting.
  expect(await countdownSeconds(student)).toBeLessThanOrEqual(shown);
  await expect(student.getByRole('radio', { name: /Gamma/ }).first()).toBeChecked();
});

test('sectional examination: only the active section is open; finishing early waits for the next window', async ({ browser }) => {
  const student = await (await browser.newContext()).newPage();
  await login(student, STUDENTS[0].email, STUDENTS[0].password);
  const admin = await (await browser.newContext()).newPage();
  await login(admin, ADMIN.email, ADMIN.password);
  const examId = await adminExamId(admin, 'Quantitative Aptitude');

  const { attemptId, token } = await startAttempt(student, examId);
  const state = await apiCall<{ paper: { sections: { id: string; title: string; state: string }[] } }>(
    student,
    'GET',
    `/api/student/attempts/${attemptId}`,
  );
  expect(state.paper.sections.map((s) => s.state)).toEqual(['active', 'upcoming', 'upcoming']);

  await openConsole(student, attemptId, token);
  await expect(student.getByRole('heading', { name: /Question 1/ })).toBeVisible();
  // A later section cannot be opened through the API either.
  const laterQuestion = (
    await apiCall<{ paper: { sections: { question_keys: string[]; subsections: { question_keys: string[] }[] }[] } }>(
      student,
      'GET',
      `/api/student/attempts/${attemptId}`,
    )
  ).paper.sections[2];
  const laterKey = laterQuestion.question_keys[0] ?? laterQuestion.subsections[0]?.question_keys[0];
  if (laterKey) {
    await expect(
      apiCall(student, 'POST', `/api/student/attempts/${attemptId}/navigate`, { question_key: laterKey, op_id: 'jump' }, {
        'X-Attempt-Session': token,
      }),
    ).rejects.toThrow(/403/);
  }

  // Finish the first section early: it locks and the waiting screen counts down to the next window.
  await apiCall(student, 'POST', `/api/student/attempts/${attemptId}/finish-section`, { section_id: state.paper.sections[0].id }, {
    'X-Attempt-Session': token,
  });
  await student.reload();
  await expect(student.getByText(/next section/i).first()).toBeVisible();
});
