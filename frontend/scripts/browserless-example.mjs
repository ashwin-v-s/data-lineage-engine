/**
 * Minimal runnable Browserless example.
 *
 * Connects to a Browserless managed browser over CDP (the connection method
 * recommended by https://docs.browserless.io/baas/quick-start), opens a public
 * page and prints its title. No local browser binary is launched, so the
 * Playwright browser download is not required for this script.
 *
 * The token is read from the BROWSERLESS_TOKEN environment variable and is
 * never written to disk or printed. Optional overrides:
 *   BROWSERLESS_ENDPOINT    managed browser endpoint
 *                           (default wss://production-sfo.browserless.io/chromium)
 *   BROWSERLESS_TARGET_URL  public page to visit (default https://example.com/)
 *
 * Usage:
 *   PowerShell:  $env:BROWSERLESS_TOKEN = '<token>'; npm run browserless:example
 *   bash:        BROWSERLESS_TOKEN=<token> npm run browserless:example
 *
 * Setup notes: docs/BROWSERLESS.md
 */
import { chromium } from '@playwright/test';

const token = process.env.BROWSERLESS_TOKEN;
if (!token) {
  console.error(
    'BROWSERLESS_TOKEN is not set. Create a token at https://browserless.io/account ' +
      'and export it before running this script; see docs/BROWSERLESS.md.',
  );
  process.exit(1);
}

const endpoint =
  process.env.BROWSERLESS_ENDPOINT || 'wss://production-sfo.browserless.io/chromium';
const targetUrl = process.env.BROWSERLESS_TARGET_URL || 'https://example.com/';

const browser = await chromium.connectOverCDP(
  `${endpoint}?token=${encodeURIComponent(token)}`,
);

try {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.goto(targetUrl, { waitUntil: 'domcontentloaded' });
  console.log(`Browserless answered from ${endpoint}`);
  console.log(`Title of ${targetUrl}: ${await page.title()}`);
} finally {
  await browser.close();
}
