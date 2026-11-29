# Kairos — Connection setup runbook by owner

**Last measured:** 2026-11-14  
**Who does what:** this document is split by owner so each person only reads their section.

---

## Measured state (2026-11-14)

| Thing | Status | Evidence |
|---|---|---|
| App Postgres DB (Supabase) | ✅ Connected | `scripts/test_connection.py` PASSED, PostgreSQL 17.6, 103 datasets, 26 import runs, 11 workspaces, `DATABASE_URL` set in Vercel Production |
| Postgres *source* connector | ❌ Never added | `source_connection = 0`, `sync_job = 0`, `GET /api/v1/sources → []`, `/sources/health → {"sources":[],"count":0}` |
| GitHub App | ❌ Not configured | `GET /integrations/github/status → {"configured":false}`, all 6 `GITHUB_APP_*` env vars missing, `GET /connections → 503` |

---

## §1 — Jatin (M1): Platform secrets + redeploy

**What you own:** Vercel project, environment variables, redeploy.

### S0 — Right now (no code changes needed)

The database is fine. Only two platform actions:

**Action 1 — Add GitHub App secrets** (Anushka will generate these and send them to you):

```
GITHUB_APP_ID
GITHUB_APP_PRIVATE_KEY      ← multi-line PEM, paste the whole thing
GITHUB_APP_SLUG
GITHUB_APP_CLIENT_ID
GITHUB_APP_CLIENT_SECRET
GITHUB_APP_CALLBACK_URL     ← https://data-lineage-engine-5i2x.vercel.app/?view=integrations
```

Add all six in **Vercel → Settings → Environment Variables → Production**, then click **Redeploy** (a running deployment won't pick up new vars).

Do not rotate `KAIROS_TOKEN_ENCRYPTION_KEY` — it is already set and rotating it would break any existing encrypted source connections.

**Action 2 — Verify after redeploy:**

```bash
curl -s -H "Authorization: Bearer $KAIROS_TEST_USER_TOKEN" \
  https://data-lineage-engine-5i2x.vercel.app/api/v1/integrations/github/status
```

Must return `{"configured":true,"missing_env":[]}`. Right now it returns `configured:false` with all 6 missing.

**Nothing else.** Postgres source connection is Anushka's; she just needs a reachable DB with a read-only user.

---

## §2 — Anushka (M2): Postgres source + GitHub App registration

**What you own:** both connection flows. The backend API is complete — this is provisioning.

### Part A — Add a Postgres source

**Prerequisites:** backend running locally on port 8000 (or use the deployed URL), `KAIROS_TEST_USER_TOKEN` set to your Supabase JWT.

The script `scripts/connect_postgres_source.py` runs all 8 steps automatically:

```bash
# Set these env vars first (never commit real values):
export KAIROS_TEST_USER_TOKEN="eyJ..."      # your Supabase JWT
export KAIROS_API_URL="http://localhost:8000"  # or Vercel URL

# Target DB (use the five disposable sources in .demo-sources/connections.json,
# OR any read-only Postgres you have access to):
export DEMO_PG_HOST="db.your-supabase-project.supabase.co"
export DEMO_PG_PORT="5432"
export DEMO_PG_DBNAME="postgres"
export DEMO_PG_USER="kairos_reader"   # read-only role, NOT superuser
export DEMO_PG_PASSWORD="..."
export DEMO_PG_SCHEMA="public"

pip install httpx
python scripts/connect_postgres_source.py
```

The script verifies:
1. `POST /sources` → `CONFIGURED`
2. `POST /sources/{id}/test` → `AUTHENTICATED` (credential-only, never discovery)
3. `POST /sources/{id}/discover` → `DISCOVERY_COMPLETE` (counts assets, writes nothing)
4. `POST /sources/{id}/sync` → `VERIFIED` (persists assets to catalog)
5. Replay sync → `replayed: true` (idempotency confirmed)
6. `GET /sources/{id}/runs` → sync_job row exists
7. `GET /sources/health` → all 12 diagnostic fields present
8. `DELETE /sources/{id}` → `REVOKED`, import evidence still in catalog

**Credential requirement (§9.4):** The role must NOT be a superuser and must NOT hold write grants. The `/test` endpoint enforces this and will return `CREDENTIAL_TOO_PRIVILEGED` if you use an admin credential. Use `kairos_reader` or equivalent.

**After it passes:** paste the full output JSON in a PR as evidence. That closes the "Postgres source: never connected" gap in `docs/M2_STATUS_2026-11-14.md`.

---

### Part B — Register the GitHub App (provisioning only, no code changes)

The code is already built. This is a GitHub/Vercel setup task.

**Step 1 — Create the GitHub App**

Go to: **GitHub → Settings → Developer settings → GitHub Apps → New GitHub App**

| Field | Value |
|---|---|
| GitHub App name | `Kairos Metadata Catalog` (or any name you like) |
| Homepage URL | `https://data-lineage-engine-5i2x.vercel.app` |
| Callback URL | `https://data-lineage-engine-5i2x.vercel.app/?view=integrations` |
| Webhook | Disable (uncheck "Active") |
| Repository permissions | **Metadata: Read** · **Contents: Read** |
| Everything else | Leave as None / disabled |

Do NOT request Administration, Actions, Secrets, or any write permission.

**Step 2 — Get the values**

After creating the App, collect these six values:

```
GITHUB_APP_ID           = the numeric App ID shown at the top of the App settings page
GITHUB_APP_SLUG         = the URL slug (e.g. "kairos-metadata-catalog")
GITHUB_APP_CLIENT_ID    = the Client ID shown in OAuth section
GITHUB_APP_CLIENT_SECRET = generate one in OAuth section → "Generate a new client secret"
GITHUB_APP_PRIVATE_KEY  = Scroll to "Private keys" → "Generate a private key"
                          This downloads a .pem file. Paste the full contents.
GITHUB_APP_CALLBACK_URL = https://data-lineage-engine-5i2x.vercel.app/?view=integrations
```

**Step 3 — Send to Jatin (M1)**

Send all six values securely (DM, not in a PR or commit). Jatin adds them to Vercel and redeploys.

**Step 4 — Verify after Jatin redeploys**

```bash
curl -s -H "Authorization: Bearer $KAIROS_TEST_USER_TOKEN" \
  https://data-lineage-engine-5i2x.vercel.app/api/v1/integrations/github/status
# Must return: {"configured":true,"missing_env":[],"token_encryption_configured":true}
```

**Step 5 — Connect a repository**

In the app: **Integrations → Connect GitHub** → install the App on a test repository → pick repo/branch → preview a SQL or dbt file → commit import.

Verify:
- `GET /api/v1/integrations/github/connections` returns exactly one row
- Preview wrote nothing (commit path is explicit)
- Replay commit is idempotent

**After it passes:** paste the status JSON + one connection row in a PR. That closes the "GitHub: not configured" gap.

---

## §3 — Gauree (M4): UI copy fixes

**What you own:** `frontend/app.js` Sources + Integrations screens.

### Fix 1 — Sources screen: remove stale limitation notice

The Sources screen currently shows (from app.js):

> *"This API does not yet support scope selection, scheduled sync, lifecycle history, or incremental cursors"*

This is now false. The backend has:
- `lifecycle_state` (16 states, returned on every source row)
- `GET /sources/{id}/runs` — sync history with start/finish/duration/counts
- `GET /sources/health` — `next_sync_at`, `sync_schedule`, 12-field rollup
- `/test` ≠ `/discover` (separate labeled steps)

**Replace the notice with the real capability list**, and render the returned fields:
- Show `lifecycle_state` as a badge (CONFIGURED / AUTHENTICATED / DISCOVERY_COMPLETE / VERIFIED / ERROR / REVOKED)
- Show `last_successful_sync_at` and `last_sync_duration_ms` where available
- Show `connection_status` from `/health` (the derived label: "Connected", "Connected but partial authorization (N gap(s))", "Credential verified", "Error", etc.)
- Keep the "configure a least-privilege read-only user first" instruction — it's correct

### Fix 2 — Sources screen: show /sources/{id}/runs

Add a "Sync history" section that calls `GET /api/v1/sources/{id}/runs` and renders the last N sync rows (started_at, status, assets_discovered, duration_ms, error_message).

### Fix 3 — Integrations screen: GitHub status card

Replace the generic failure when `/connections` returns 503 with a proper status card:

```js
// Call GET /api/v1/integrations/github/status
// If configured: false → show "Not configured" with a "Set up" link to docs
// If configured: true  → show "Ready to connect" and the Connect button
// Never claim GitHub is connected until configured:true AND at least one connection row
```

Right now `configured: false` causes the page to show a raw API error. The card should instead say: **"GitHub App not configured — ask your platform admin to add the six GITHUB_APP_* environment variables"** with a link to `docs/GITHUB_REPOSITORY_CONNECTOR.md`.

### Fix 4 — Integrations screen: query-log scope gate

The `postgres_query_log` import kind is in the backend but **must be hidden** until the workspace owner explicitly enables it. Add a toggle in Source settings:

> ☐ Enable query-log capture (requires elevated grant — read docs before enabling)

When unchecked (default), `postgres_query_log` does not appear in the Import metadata file type dropdown. When checked, it appears with the disclaimer: *"Query-log lineage is POSSIBLE evidence from past SQL text, not proof of execution."*

---

## §4 — Summary of open actions

| Action | Owner | Unblocked by |
|---|---|---|
| Run `scripts/connect_postgres_source.py`, paste JSON in PR | Anushka (M2) | Available now |
| Register GitHub App, collect 6 values, send to Jatin | Anushka (M2) | Available now |
| Add 6 GitHub env vars to Vercel, redeploy | Jatin (M1) | Anushka sends the values |
| Verify `configured:true`, connect a repo, paste JSON | Anushka (M2) | Jatin redeploys |
| Remove stale sources capability notice | Gauree (M4) | Available now |
| Add sync history section to Sources screen | Gauree (M4) | Available now |
| GitHub status card (configured/not) | Gauree (M4) | Available now |
| Query-log scope gate in Import UI | Gauree (M4) | Available now |
| MLflow adapter | Anushka (M2) | M5 confirms evidence semantics |
| RAG trace adapter | Anushka (M2) | M5 confirms evidence kind |
