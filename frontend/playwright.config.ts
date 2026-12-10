/**
 * End-to-end tests run against a production-style stack:
 *   - a dedicated PostgreSQL database `paperline_e2e` (recreated in global setup),
 *   - Django on http://127.0.0.1:8012 serving the *built* frontend (same origin).
 *
 * Run with `npm run e2e` (builds first). On Windows the installed Microsoft
 * Edge is used, so no browser download is needed; set PW_CHANNEL='' to use
 * Playwright's bundled Chromium instead.
 */
import { defineConfig, devices } from '@playwright/test';
import { E2E_BASE_URL, E2E_ENV } from './e2e/env';

const channel = process.env.PW_CHANNEL ?? (process.platform === 'win32' ? 'msedge' : undefined);

export default defineConfig({
  testDir: './e2e',
  timeout: 120_000,
  expect: { timeout: 10_000 },
  // Actions wait at most 15 s so a missing control fails fast instead of running to the test timeout.
  // Artifacts live in their own folder: screens/ (viewport screenshots) must survive the pre-run cleanup.
  outputDir: 'test-results/artifacts',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  use: {
    actionTimeout: 15_000,
    baseURL: E2E_BASE_URL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    ...(channel ? { channel } : {}),
  },
  projects: [{ name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } }],
  webServer: {
    // Resets the e2e database, migrates, seeds demo data, then serves Django.
    command: 'node e2e/serve.mjs',
    url: `${E2E_BASE_URL}/api/health`,
    reuseExistingServer: Boolean(process.env.PW_REUSE_SERVER),
    timeout: 180_000,
    env: E2E_ENV,
  },
});
