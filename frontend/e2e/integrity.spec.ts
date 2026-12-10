/**
 * Tab-switch integrity: one switch is allowed, the second auto-submits.
 * Browser visibility is simulated by overriding `document.visibilityState`
 * and dispatching `visibilitychange`, exactly what a real tab change does.
 */
import { expect, test, type Page } from '@playwright/test';
import { ADMIN, STUDENTS } from './env';
import { apiCall, createPublishedExam, isoFromNow, login, uniqueName } from './helpers';

/** Pretend the tab went to the background ('hidden') or came back ('visible'). */
async function setVisibility(page: Page, state: 'hidden' | 'visible') {
  await page.evaluate((s) => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => s });
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => s === 'hidden' });
    document.dispatchEvent(new Event('visibilitychange'));
  }, state);
}

/** One away-and-back trip long enough to be reported as its own period (the console merges trips < 1.5 s apart). */
async function leaveAndReturn(page: Page) {
  await setVisibility(page, 'hidden');
  await page.waitForTimeout(400);
  await setVisibility(page, 'visible');
}

test('tab switches: warning at the limit, auto-submit beyond it, reload never counts', async ({ browser }) => {
  const admin = await (await browser.newContext()).newPage();
  await login(admin, ADMIN.username, ADMIN.password);
  const examId = await createPublishedExam(admin, {
    title: uniqueName('E2E integrity'),
    settings: {
      timing_mode: 'individual',
      duration_seconds: 600,
      opens_at: isoFromNow(-60),
      latest_start_at: isoFromNow(3600),
      policies: { integrity: { tab_switch_limit: 1, on_exceed: 'auto_submit' } },
    },
  });
  const stored = await apiCall<{ policies: { integrity: { tab_switch_limit: number; on_exceed: string } } }>(
    admin, 'GET', `/api/admin/exams/${examId}`);
  expect(stored.policies.integrity).toMatchObject({ tab_switch_limit: 1, on_exceed: 'auto_submit' });

  const student = await (await browser.newContext()).newPage();
  await login(student, STUDENTS[0].username, STUDENTS[0].password);
  await student.goto(`/exams/${examId}`);
  // The instructions state the rule before the student starts.
  await expect(student.getByText(/Switching away from this tab is recorded/)).toBeVisible();
  await student.getByRole('checkbox', { name: /I have read these instructions/ }).check();
  await student.getByRole('button', { name: 'Start examination' }).click();
  await expect(student.getByRole('button', { name: 'Submit test' })).toBeVisible();
  const attemptId = /attempt\/([0-9a-f-]+)/.exec(student.url())![1];
  const violations = async () =>
    (await apiCall<{ integrity?: { violation_count: number } }>(student, 'GET', `/api/student/attempts/${attemptId}`)).integrity
      ?.violation_count ?? 0;

  // A page reload is not a tab switch: no dialog, nothing recorded.
  await student.reload();
  await expect(student.getByRole('button', { name: 'Submit test' })).toBeVisible();
  await student.waitForTimeout(2000);
  await expect(student.getByRole('dialog', { name: 'You left the exam window' })).toHaveCount(0);
  expect(await violations()).toBe(0);

  // First switch: allowed, but the student is told how many are used.
  await leaveAndReturn(student);
  const warning = student.getByRole('dialog', { name: 'You left the exam window' });
  await expect(warning).toBeVisible({ timeout: 15_000 });
  await expect(warning).toContainText('1 of 1');
  await expect(warning).toContainText('permitted tab switches used');
  await expect(warning).not.toContainText('exceeded');
  expect(await violations()).toBe(1);
  await warning.getByRole('button', { name: /I understand/ }).click();
  await expect(warning).toHaveCount(0);

  // Reloading after a recorded switch still adds nothing.
  await student.reload();
  await expect(student.getByRole('button', { name: 'Submit test' })).toBeVisible();
  await student.waitForTimeout(2000);
  expect(await violations()).toBe(1);

  // Second switch exceeds the limit: the attempt is submitted and the console lands on the receipt.
  await leaveAndReturn(student);
  await expect(student).toHaveURL(new RegExp(`/attempt/${attemptId}/receipt$`), { timeout: 15_000 });
  await expect(student.getByText('Tab-switch limit exceeded (submitted automatically)')).toBeVisible();
  const receipt = await apiCall<{ reason: string }>(student, 'GET', `/api/student/attempts/${attemptId}/receipt`);
  expect(receipt.reason).toBe('integrity');
});
