import { defineConfig, devices } from '@playwright/test';

/**
 * Playwright config for the browser-level app-shell smoke test.
 *
 * Server: the app is booted with the project's own Vite dev server
 * (`npm run dev` -> `vite`), which serves `frontend/index.html` verbatim,
 * including its `<script type="module" src="/src/main.jsx">` and
 * `<script type="module" src="/personalization.js">` entry points. Vite is the
 * server that actually serves the real shell; `scripts/run_ui.py` instead
 * builds the bundle and serves it from the Python backend on port 8000, which
 * also requires the FastAPI app (and Supabase config) to be running.
 *
 * The suite is deliberately backend-free: `vite.config.js` proxies `/api/*`
 * to `http://127.0.0.1:8000`, but no backend exists in CI. That is fine for a
 * shell smoke test — the React root mounts synchronously and `auth.js` handles
 * the unreachable config endpoint gracefully.
 *
 * Browserless mode (opt-in, see docs/BROWSERLESS.md): when BROWSERLESS_TOKEN is
 * set in the environment the same specs run on a Browserless managed browser
 * over CDP instead of a locally launched Chromium. That browser is remote, so
 * it cannot reach this machine's Vite dev server: in this mode E2E_BASE_URL
 * must point at a publicly reachable deployment of the app and the local
 * webServer is not started. With BROWSERLESS_TOKEN unset nothing changes.
 */
const browserlessToken = process.env.BROWSERLESS_TOKEN;
const browserlessEndpoint =
  process.env.BROWSERLESS_ENDPOINT || 'wss://production-sfo.browserless.io/chromium';
const browserlessWsEndpoint = browserlessToken
  ? `${browserlessEndpoint}?token=${encodeURIComponent(browserlessToken)}`
  : undefined;
const targetBaseUrl = process.env.E2E_BASE_URL;

if (browserlessWsEndpoint && !targetBaseUrl) {
  throw new Error(
    'BROWSERLESS_TOKEN is set but E2E_BASE_URL is not. A Browserless managed browser cannot ' +
      'reach http://127.0.0.1:3000; point E2E_BASE_URL at a publicly reachable deployment.',
  );
}

export default defineConfig({
  // Explicitly scope collection to e2e/ so Playwright can never pick up the
  // Vitest files under `__tests__/**` (`*.test.js`).
  testDir: './e2e',
  testMatch: '**/*.spec.js',
  // claims.spec.js is a honesty-gate spec that requires a running backend
  // and authenticated session. It is excluded from the shell-smoke CI suite
  // (which is intentionally backend-free) and runs manually against the
  // deployed URL. See docs/DEMO_SCRIPT.md for the browser honesty gate.
  testIgnore: ['**/claims.spec.js'],
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: process.env.CI ? 1 : undefined,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: targetBaseUrl || 'http://127.0.0.1:3000',
    headless: true,
    trace: 'on-first-retry',
  },
  projects: browserlessWsEndpoint
    ? [
        {
          name: 'browserless-chromium',
          use: {
            ...devices['Desktop Chrome'],
            connectOptions: { wsEndpoint: browserlessWsEndpoint },
          },
        },
      ]
    : [
        {
          name: 'chromium',
          use: { ...devices['Desktop Chrome'] },
        },
      ],
  webServer: browserlessWsEndpoint
    ? undefined
    : {
        command: 'npm run dev',
        url: 'http://127.0.0.1:3000',
        reuseExistingServer: !process.env.CI,
        timeout: 120_000,
        stdout: 'pipe',
        stderr: 'pipe',
      },
});
