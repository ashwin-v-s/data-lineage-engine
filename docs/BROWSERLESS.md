# Browserless managed browsers for the Playwright e2e workflow

The `frontend/` Playwright suite (`frontend/playwright.config.js`,
`frontend/e2e/**`) runs on a locally launched Chromium by default. It can also
run the same specs on [Browserless](https://docs.browserless.io/baas/quick-start)
managed browsers, which is useful when a machine cannot install or run a local
browser, or when the suite is pointed at a deployed environment.

Only this workflow changes. Vitest (`npm test`) and the Python test suites are
untouched.

## Setup

1. Create an account and copy an API token from the
   [Browserless dashboard](https://browserless.io/account).
2. Export the token in the shell that runs the suite. It is read from the
   environment only - never commit it, and `.env.example` keeps it empty:

   ```powershell
   $env:BROWSERLESS_TOKEN = '<token>'
   ```

   ```bash
   export BROWSERLESS_TOKEN='<token>'
   ```

3. Point the suite at a publicly reachable deployment of the app. A Browserless
   browser is remote, so it cannot reach the local Vite dev server on
   `127.0.0.1:3000`; the config refuses to start the remote run without it and
   does not start the local `webServer` in this mode:

   ```powershell
   $env:E2E_BASE_URL = 'https://<deployment-host>'
   ```

4. Run the suite from `frontend/`:

   ```powershell
   npm run test:e2e
   ```

With `BROWSERLESS_TOKEN` unset, `npm run test:e2e` behaves exactly as before:
local Chromium against `http://127.0.0.1:3000` with the Vite `webServer`.

## Minimal runnable example

`frontend/scripts/browserless-example.mjs` connects to Browserless over CDP,
opens a public page and prints its title. It launches no local browser:

```powershell
cd frontend
$env:BROWSERLESS_TOKEN = '<token>'
npm run browserless:example
```

Expected output:

```text
Browserless answered from wss://production-sfo.browserless.io/chromium
Title of https://example.com/: Example Domain
```

Optional overrides: `BROWSERLESS_ENDPOINT` (default
`wss://production-sfo.browserless.io/chromium`) and `BROWSERLESS_TARGET_URL`
(default `https://example.com/`). Use another regional endpoint from
[Connection URL patterns](https://docs.browserless.io/baas/connection-url-patterns)
if the target sites are closer to that region.

## Notes

- The connection uses Chrome DevTools Protocol (`chromium.connectOverCDP`), the
  method Browserless documents as recommended.
- The token is appended as the `token` query parameter on the endpoint. It is
  never logged by the project code and must not be committed; `.env.example`
  declares `BROWSERLESS_TOKEN=` empty.
- Browserless bills per browser unit, so keep the remote run opt-in.
