# Kairos — Step-by-Step per Owner (with sign-off ledger)

**Purpose:** the ordered, executable version of `docs/REMAINING_WORK_BY_OWNER.md`. Each owner works top to bottom; each step names the files, the command, and the evidence that closes it. Tick nothing in §7 without the evidence link.

**Team (5):** M1 @Jat-in32006 · M2 @AnaaMorr · M3 @ashwin-v-s · M4 @gaureehatkar · M5 @pranav-samal

**Baseline (re-measured 2026-11-28):** `pytest -q` 886 passed / 83 skipped · `cd frontend && npx vitest run` 157 passed · deployed `/healthz` 200 · `check_ui_claims.py` PASS · `check_openapi_drift.py` unchanged (134 paths). Green tests are the floor, not the finish line.

---

## 0. Sequencing across the team

| Order | Who | Why first |
| --- | --- | --- |
| 1 | **M1** S1–S3 (`data:preview` + read-only runner) | Blocks M4's entire executed-quality step |
| 1 | **M5** S1–S3 (stale claims, GT audit, benchmark discrimination) | Independent; the report currently overstates the result |
| 1 | **M2** S1–S2 (live source) / **M3** S1–S2 (embeddings) | Both blocked only on credentials |
| 2 | **M4** S1–S3, **M2** S3–S5, **M3** S3–S4, **M1** S4–S5 | Depends on order-1 outputs |
| 3 | **M5** S4–S5 (full matrix + report), **M4** S4–S6, **M2** S6–S7 | Needs the earlier pieces |
| 4 | All P2 items + **M5** S6 (honesty gate) + §7 sign-off | Final gate |

Merge rule for every step: branch `feature/mN-<slug>` → PR with the TEAM_GUIDE ten-item description → green `ci` (`pytest`, ruff, OpenAPI drift, UI claims, coverage floor 45 %) → one approval. Never push to `main`.

---

## 1. M1 — @Jat-in32006

**Goal:** the platform grants exactly the access it claims, and agents can read it safely.

### S0 — Provision the GitHub App secrets (with M2)
1. M2 registers the GitHub App and hands over six values: `GITHUB_APP_ID`, `GITHUB_APP_PRIVATE_KEY`, `GITHUB_APP_SLUG`, `GITHUB_APP_CLIENT_ID`, `GITHUB_APP_CLIENT_SECRET`, `GITHUB_APP_CALLBACK_URL`.
2. Add all six in Vercel → Project → Settings → Environment Variables → **Production**, then **redeploy** (a running deployment does not pick up new env vars).
3. `KAIROS_TOKEN_ENCRYPTION_KEY` is already set in Production — do not rotate it for this.
4. Verify with a signed-in `GET /api/v1/integrations/github/status`: `configured: true`, `missing_env: []`. Today it returns `configured: false` and all six names missing.

### S1 — Add the `data:preview` permission (blocks M4)
1. Open `backend/app/auth.py`; find the role/permission map next to `require_role`.
2. Add a `data:preview` permission, granted only to workspace owner/admin, **off by default**. Add an `require_permission("data:preview")`-style dependency if one does not exist.
3. Add `tests/test_data_preview_permission.py`: a member without it gets **403**, owner with it passes, and a viewer cannot self-grant via request body.
4. Regenerate the contract: `python scripts/export_openapi.py`.

**Done when:** the 403 test exists and the permission appears in `docs/openapi.json` where the runner route needs it.

### S2 — Build the read-only query runner
1. New module `backend/app/services/readonly_query.py`:
   - opens the source connection, runs `SET TRANSACTION READ ONLY` and a statement timeout;
   - accepts **one** parameterised `SELECT` only (reject `;`-separated statements, `INSERT/UPDATE/DELETE/DDL`, `COPY`, `pg_sleep`);
   - caps rows (e.g. 1,000) and bytes, returns named diagnostics rather than truncating silently;
   - never logs the SQL values or credentials.
2. Wire it to the existing source-credential decrypt path (`backend/app/api/routes/sources.py::_load_config`), not to a new credential store.
3. Tests `tests/test_readonly_query.py`: write statement rejected, multi-statement rejected, timeout returns a named error, happy path returns rows under a rollback-only fixture.

**Done when:** `pytest -q tests/test_readonly_query.py` passes and no write path exists in the module.

### S3 — Use the runner from quality (with M4)
1. In `backend/app/api/routes/quality.py`, replace the hard 501 at line ~156 with the runner call **only** when `data:preview` is granted; keep 501 with the current message when it is not.
2. `supported: false` in the capability payload must flip to true only when both the grant and the runner are available.
3. Test: granted + runner ⇒ assertion persists a `quality_result`; ungranted ⇒ 501, no row.

**Done when:** M4 S2's custom-SQL assertion executes through this path in `tests/test_quality_governance.py`.

### S4 — MCP server for agent access
1. New `backend/app/api/routes/mcp.py` (mount under `/api/v1/mcp`) exposing read-only tools: `search_assets`, `get_asset`, `get_lineage`, `get_impact`, `get_quality`, `list_incidents`.
2. Authenticate with the existing API-key dependency from `backend/app/api/routes/api_keys.py`; reuse the same workspace scoping as the HTTP routes — no new auth mechanism, no service-role key in the tool.
3. Tests: keyless call 401, viewer key lists only its workspace, every tool returns the same shape as its HTTP counterpart.
4. Document tool schemas in `docs/MCP.md` and add the endpoint family to `docs/openapi.json`.

**Done when:** an MCP client (or `curl`) lists a real asset with a workspace key and gets 401 without one. Coordinate the tool shapes with @ashwin-v-s.

### S5 — Stewardship approval that grants access
**Built at catalog level (2026-11-28):** `backend/migrations/0020_stewardship_grants.sql` adds `stewardship_grant`; approving an `access` request inserts one `ACTIVE` `SOURCE_PREVIEW` grant for the requester (idempotent via a partial unique index), writes a `STEWARDSHIP_GRANT` `audit_event`, and returns the grant. `GET /api/v1/stewardship/grants` lists active grants (own, or all for owner/admin) and `POST /api/v1/stewardship/grants/{id}/revoke` revokes one with a `STEWARDSHIP_GRANT_REVOKED` audit event. `require_permission("data:preview")` still allows owner/admin; everyone else is allowed only for an asset with an active grant (`backend/app/services/asset_access.py`). Tests: `tests/test_stewardship_grants.py`.

**Not done:** this is a Kairos entitlement, not a warehouse `GRANT`; the M4 UI half is still required. Apply migration 0020 before relying on it — until it is applied, approval succeeds with an explicit `grant_note` and no grant row.

1. In `backend/app/api/routes/stewardship.py`, on approve: create the grant through the same path used by source scope grants, append an `audit_event` (who, when, scope), and return the grant id.
2. If the workspace cannot grant (no source credential / policy), return an explicit refusal — never a silent success.
3. Tests: approve ⇒ grant row + audit event; reject ⇒ no grant; repeat approve is idempotent.

**Done when:** M4 S8's UI button produces a visible grant state. (Backend path and tests are complete; this UI condition is still open.)

### S6 — Two-real-user walkthrough (demo gate, no code)
1. Provision a second Supabase user; sign in as user B in the browser.
2. Show the empty/different workspace, switch back to A, screenshot both.
3. Append the screenshots and workspace ids to `docs/DEMO_1_SIGNIN_WORKSPACE_ISOLATION.md` under the existing "still needs a human" note.

**Done when:** that doc no longer says the two-user browser step is pending.

### S7 — Close out
`python -m pytest -q` · `python -m ruff check backend/app scripts` · `python scripts/check_openapi_drift.py` · `python scripts/check_ui_claims.py` · PR.

---

## 2. M2 — @AnaaMorr

**Goal:** more than one real source type, proven live, with honest incremental behaviour.

**Connection audit — measured 2026-11-28 (do not re-verify from scratch):**

| Connection | State | Evidence |
| --- | --- | --- |
| App database (Supabase Postgres) | **CONNECTED** | `python scripts/test_connection.py` → PASSED, PostgreSQL 17.6; 103 datasets, 26 import runs, 11 workspaces; `DATABASE_URL` present in Production |
| Postgres **source** connector | **NOT CONNECTED** | `source_connection = 0`, `sync_job = 0`; `GET /api/v1/sources` → `[]`; `GET /api/v1/sources/health` → `{"sources":[],"count":0}` |
| GitHub App connector | **NOT CONFIGURED** | `GET /api/v1/integrations/github/status` → `configured:false`, missing all six `GITHUB_APP_*`, `token_encryption_configured:true`; `/integrations/github/connections` → 503 "The GitHub connector is not configured"; `github_connection = 0` |

The code and the UI for both connectors exist. Postgres is missing a reachable target database plus the create → test → preview → sync run; GitHub is missing App registration, six secrets (M1 S0), a redeploy, and one installation.

### S1 — Unblock the live source
1. Put `KAIROS_TOKEN_ENCRYPTION_KEY` in the ignored `.env` (never chat/code); restart the backend.
2. `python scripts/test_connection.py` ⇒ PASS.
3. Confirm `source_connection` count is readable: `python scripts/db/list_tables.py`.

### S2 — Run the PostgreSQL connector end to end
1. Create a reachable read-only source through `POST /api/v1/sources` with a `kairos_reader`-style role (no superuser, no write grants).
2. Call in order and keep the JSON: `/test` (credential only) → `/discover` → `/preview` → `/sync` → `GET /catalog`.
3. Assert: one `source_connection` row, `sync_job` rows, discovered assets in the catalog, `permission_gaps` empty or explicitly listed.
4. Record the request ids in the PR and in `docs/COMPETITOR_ANALYSIS_2026-11.md` §5 item 1.

**Done when:** connect → discover → sync → catalog readback is pasted in the PR.

### S3 — Incremental sync proof + schedule
1. In `backend/app/api/routes/sources.py::sync_source`, use `sync_cursor`/`next_sync_at` per mode; write created/updated/unchanged/deleted counts.
2. Test in `tests/test_sources_routes.py`: second sync with no changes reports unchanged and imports zero new assets; changing one table imports exactly it; same-key replay is idempotent.
3. Add a durable scheduled job record (follow `scripts/db/configure_freshness_cron.py` and `docs/FRESHNESS_SCHEDULER.md`); record the D12 decision in `docs/DECISION_LOG.md`.

**Done when:** the delta test passes and one scheduled run exists in the DB.

### S4 — GitHub live + refresh
1. Register a GitHub App (Settings → Developer settings → GitHub Apps). Permissions: **Repository metadata: Read** and **Contents: Read** only — no write, no admin.
2. Authorization callback URL: `https://data-lineage-engine-5i2x.vercel.app/?view=integrations` (the frontend route). Do **not** register `/api/v1/integrations/github/callback`; that is the server-side exchange endpoint.
3. Generate a private key; send the six values to M1 (S0) and have them added to Production + redeployed.
4. In the app: Integrations → Connect GitHub → install on one repo → list repos/branches/tree → preview a SQL or dbt file → commit the import.
5. Verify: `/integrations/github/status` → `configured:true`; one `github_connection` row; preview wrote nothing to the catalog; commit is idempotent on replay.
6. Remaining code gap: commit-cursor/background refresh (automatic sync is not implemented); document it as user-initiated in `docs/GITHUB_REPOSITORY_CONNECTOR.md` until built.

**Done when:** a real repo is browsed, previewed and imported; a refresh imports only new commits.

### S5 — Adapter framework + first two warehouses
1. Extract the shared contract from `ingestion/postgres_source.py` into `ingestion/base.py` (discover, preview, diagnostics, provenance).
2. Implement Snowflake and BigQuery discovery adapters with fixture-backed tests (live only when credentials exist); each returns named diagnostics for unsupported content.
3. Register both in the source-kind registry used by `POST /sources`.

**Done when:** `pytest -q tests/test_sources_*` covers both adapters offline and the API lists them as available.

### S6 — MLflow, RAG trace, profiler, query-log honesty
1. `ingestion/mlflow/` — read `dataset_inputs`; emit training lineage `OBSERVED` for training, column inference `UNKNOWN`; never-proves sentence: *"that every feature contributed at inference."*
2. `ingestion/rag_trace/` — retrieval/generation `OBSERVED`, factual correctness `UNKNOWN`.
3. `ingestion/profiler/` — profile as a run with its own `observed_at`, never a standing asset attribute.
4. Query-log: confirm `ingestion/postgres_query_log.py` is selectable in the import UI **only** when the workspace granted the `postgres_query_log` scope; edges land as `POSSIBLE` with the never-proves sentence.

**Done when:** each adapter has a fixture test and a visible label in the UI; the query-log option is hidden without the grant.

### S7 — Query-log usage analytics
1. Rank assets by executions and distinct users from ingested query logs.
2. Add the read endpoint + UI column (with M4), labelled "query-log derived" — never mixed with `asset_engagement` UI opens.

**Done when:** an imported query log changes the ranking and the label says where the number came from.

### S8 — Close out
`pytest -q tests/test_ingest* tests/test_sources*` · OpenAPI regen · PR with the live transcripts.

---

## 3. M3 — @ashwin-v-s

**Goal:** search is genuinely semantic, and the catalog can be curated.

### S1 — Turn semantic search on
1. Add `OPENAI_API_KEY` to the ignored `.env` (team-owned secret; never chat).
2. `python scripts/backfill_embeddings.py --dry-run` → then `--limit 5` → then full run; confirm a non-zero embedded count.
3. `GET /api/v1/search/hybrid?mode=semantic` must return 200 with `mode: "semantic"`, not 503.

**Done when:** the backfill output and a semantic response are pasted in the PR.

### S2 — Keep embeddings current
1. Hook embedding generation into the metadata update path (`backend/app/api/routes/metadata.py`) or a `projection_outbox`-style queue.
2. Test: editing a description re-embeds that asset; a failed embed leaves the old vector and records a diagnostic (no silent staleness).

**Done when:** the update test passes and a re-run does not duplicate vectors.

### S3 — Search UI: mode + why-matched
1. Add a keyword/semantic/hybrid control and a "why this matched" label (keyword hit vs vector score band, never a raw percentage) to the search screen in `frontend/app.js`/`frontend/src`.
2. Keep the honest fallback visible when semantic is unavailable.
3. `python scripts/check_ui_claims.py` must stay PASS.

**Done when:** the control exists in the browser and the fallback copy is accurate.

### S4 — Saved searches and collections
1. Migration `0020_saved_searches.sql`: `saved_search`, `collection`, `collection_item`, workspace RLS.
2. Routes in `backend/app/api/routes/search.py` (or a new `collections.py`): CRUD, membership-scoped reads.
3. Tests: cross-workspace read returns nothing; saving the same query twice is idempotent.
4. UI entry points on the search screen and asset list.

**Done when:** a saved query survives reload and a collection is shareable inside a workspace only.

### S5 — Manual lineage editing with audit
1. `POST/PATCH/DELETE /api/v1/lineage/edges` with `provenance: MANUAL`, author and timestamp.
2. Append an `audit_event`; never render a manual edge as `OBSERVED`.
3. Test: manual edge appears in the graph with the MANUAL label; audit trail lists it.

### S6 — Asset README
1. Add long-form documentation (beyond the 500-char description) using the existing `asset_version` versioning path.
2. Render it on the asset profile; keep rollback working.

### S7 — Close out
`pytest -q tests/test_*search* tests/test_lineage* tests/test_catalog_limits.py` · OpenAPI regen · `npx vitest run` · PR.

---

## 4. M4 — @gaureehatkar

**Goal:** governance executes, enforces and reaches people outside the app.

### S1 — Assertion types (after M1 S1–S3)
1. Extend the quality schema/migration with `volume`, `column_value`, `anomaly` types alongside the existing metadata checks.
2. Implement evaluation in `backend/app/api/routes/quality.py` + a service; each result stores evidence, threshold, observed value.
3. Tests in `tests/test_quality_governance.py`: a volume drop fails, a null spike fails, a passing case stores PASS, a failure opens exactly one incident.

**Done when:** three new types produce stored results and one incident on failure.

### S2 — Custom SQL through the reviewed runner
1. Replace the 501 path with M1's runner when `data:preview` is granted.
2. Enforce parameterisation and read-only; store the SQL and the evidence with the result.
3. Test: write SQL is rejected; a valid aggregate returns PASS/FAIL.

### S3 — Contract enforcement
1. Evaluate contract clauses through their linked assertions during evaluation.
2. Compute `MONITOR` / `WARN` / `BLOCK` and expose a contract health verdict (`GET /governance/contracts/{id}/health`).
3. Render the enforcement mode and verdict on the asset profile.

**Done when:** contract v1→v2 shows different verdicts from real assertion results.

### S4 — Slack / Teams channels
1. `notification_channel` table (workspace, kind, secret, event filters) + delivery service.
2. Signed webhook delivery with retry/backoff; a failed delivery is recorded, never reported as sent.
3. Settings UI to add/test a channel; per-event routing.

**Done when:** one real Slack message arrives and its delivery row exists.

### S5 — Activity feed and announcements
1. Read model over `audit_event` (workspace-wide, paginated).
2. Announcement records + scheduled publish.
3. Shell view with filters; every row links to the affected asset.

### S6 — Description/tag propagation
1. Copy the PII propagation pattern (`backend/app/services/pii_propagation.py`) into metadata propagation: dry-run, write, idempotent re-run, rollback.
2. Evidence points at the exact edge ids; downstream values are proposals, not overwrites.
3. UI: propagate button with preview + rollback on the asset/lineage screen.

### S7 — Column-level quality + per-column scorecard
1. Store results per column where the assertion is column-scoped.
2. Render a per-column scorecard on the asset profile, capability-gated.

### S8 — Stewardship grant UI
1. Wire approve/reject to M1 S5's grant path; show the resulting access state and audit entry.

### S9 — Close out
`pytest -q tests/test_quality* tests/test_incidents.py tests/test_notifications* tests/test_freshness*` · `npx vitest run` · PR.

---

## 5. M5 — @pranav-samal

**Goal:** the claim matches the measurement, and the product gate catches dishonesty in a browser.

### S1 — Correct the three stale statements (do this first, it is 30 minutes)
1. `docs/DEMO_SCRIPT.md:219` — remove "no deployed URL — Vercel deployment is pending" and "`run_real()` is not yet wired"; replace with today's truth (deployed URL, real runner works, scheduler runs).
2. `research/experiments/run.py` module docstring — "REAL MODE … not yet fully wired" is false; state the ReferenceInterpreterProvider caveat instead.
3. `research/protocol/v1.yaml` header — "Status: PARTIAL … team fields still TBD" is stale; only the three run-time environment fields are `TBD`, and they are auto-filled.
4. `python scripts/check_ui_claims.py` must stay PASS.

### S2 — Ground-truth independence audit
1. Read `research/ground_truth/reference_interpreter.py` and one case (`research/benchmarks/W03_case_when.yaml`); write down how each label was derived.
2. Add a test asserting the case GT is not generated from the predictor's output (e.g. GT hash stable when predictor code changes).
3. Record the finding in `docs/RESEARCH_LOG.md` (extend R-01) and, if it is semi-automated, say exactly what is and is not independent.

**Done when:** the independence claim in the report is backed by that test.

### S3 — Make the benchmark discriminate
1. **Known problem:** `research/results/summary.md` (generated 2026-11-05, 10 cases) says **"Overall verdict: Supported"** while proposed, B2, B3 and B4 all score `committed_accuracy = 1.0` at level 0 — the cases cannot separate the engine from trivial baselines. A fresh real 0 %-loss run on 13 cases reproduces the tie.
2. Add cases that force separation: complete-negative-evidence runs, ambiguous/partial coverage, mixed granularity, cases where B2's "absence = not propagated" must be wrong.
3. Bump `benchmark_version`, freeze hashes, keep `held_out` untouched.

**Done when:** at level 0 at least one baseline is measurably worse than the engine for a stated reason.

### S4 — Run the full matrix to completion
1. `python scripts/run_benchmark_matrix.py` — it runs 6 mechanisms × 6 levels × 3 seeds = 108 real runs on all committed cases and writes `research/results/summary.json` + `summary.md`.
   - Do **not** pass `--help` (the script ignores it and starts the matrix).
   - `research/results/` is git-ignored, so commit the **hashes and the summary table**, not the raw artifacts.
2. Confirm `Cases: 13`, all 108 runs complete, and the K1–K8 table regenerates.

### S5 — Write the report
1. `docs/RESULTS_REPORT.md`: per-mechanism table, K1–K8 verdicts, explicit limitations (semi-automated GT, 13-case SQL subset, mixed granularity untested, dataset-level runtime evidence).
2. Replace `docs/BENCHMARK_RESULTS.md`'s plumbing-only banner with the current result, or keep the plumbing file clearly quarantined and link the real report.
3. Never quote the old "Supported" verdict until S3/S4 reproduce it.

### S6 — Browser-level honesty gate
1. New `frontend/e2e/honesty.spec.js` using a signed-in `storageState` (credentials from git-ignored `.env`, never hard-coded).
2. For each nav view assert: the expected endpoint was called with 2xx, at most **one** provenance banner, and no "live/persisted/catalog API" wording when zero authenticated calls succeeded.
3. Add a forced-failure case (route abort) asserting an error state, never a fixture.
4. Run against `https://data-lineage-engine-5i2x.vercel.app` in a `e2e-live` job with secrets; keep the backend-free shell smoke separate.

**Done when:** the spec fails on today's known-risky screens if they lie, and passes when they do not.

### S7 — Demo run-through
1. Walk `docs/DEMO_SCRIPT.md` against the deployed URL end to end; fix any step the app no longer matches.
2. Record the pre-conditions block (auth green, migrations, deployed URL) with today's values.

### S8 — Close out
`python research/experiments/run.py` · `python scripts/check_ui_claims.py` · `npx playwright test` · PR.

---

## 6. Shared external blockers

| Blocker | Owner who needs it | Until then |
| --- | --- | --- |
| `OPENAI_API_KEY` | M3 S1 | `mode=semantic` stays 503; UI stays keyword-labelled |
| Reachable PostgreSQL source + `KAIROS_TOKEN_ENCRYPTION_KEY` | M2 S1–S2 | `source_connection = 0` |
| GitHub App ID / key / installation | M2 S4 | no live repo import |
| SMTP + `KAIROS_PUBLIC_APP_URL` | M4 invitations | routes exist, no email |
| Slack/Teams app credentials | M4 S4 | in-app + email only |
| Warehouse credentials | M2 S5 | adapters fixture-tested only |

Secrets belong in the ignored `.env` or the deployment secret store — never in chat, code, screenshots or `docs/`.

---

## 7. Sign-off ledger

Each owner ticks a row only with the evidence attached (PR link, test name, API transcript, screenshot). An unticked row is an open step; a ticked row without evidence is a status claim, which is what this project is trying to avoid.

| Owner | Step | Status | Evidence (PR / test / transcript) |
| --- | --- | --- | --- |
| @Jat-in32006 | M1 S1 `data:preview` permission | ☑ | `membership.PERMISSIONS`; `tests/test_data_preview_permission.py` (2026-11-28) |
| @Jat-in32006 | M1 S2 read-only runner | ☑ | `backend/app/services/readonly_query.py`; `tests/test_readonly_query.py` |
| @Jat-in32006 | M1 S3 quality wiring | ☑ | `quality.py` custom-sql branch; `tests/test_quality_governance.py` |
| @Jat-in32006 | M1 S4 MCP server | ☐ | |
| @Jat-in32006 | M1 S5 stewardship grant | ☐ | |
| @Jat-in32006 | M1 S6 two-user walkthrough | ☐ | |
| @AnaaMorr | M2 S1 live-source env | ☐ | |
| @AnaaMorr | M2 S2 PG connect→sync→readback | ☐ | |
| @AnaaMorr | M2 S3 incremental sync + schedule | ☐ | |
| @AnaaMorr | M2 S4 GitHub live + refresh | ☐ | |
| @AnaaMorr | M2 S5 Snowflake + BigQuery | ☐ | |
| @AnaaMorr | M2 S6 MLflow / RAG / profiler / query-log honesty | ☐ | |
| @AnaaMorr | M2 S7 query-log usage analytics | ☐ | |
| @ashwin-v-s | M3 S1 embeddings backfill | ☐ | |
| @ashwin-v-s | M3 S2 re-embed on change | ☐ | |
| @ashwin-v-s | M3 S3 search mode + why-matched | ☐ | |
| @ashwin-v-s | M3 S4 saved searches + collections | ☐ | |
| @ashwin-v-s | M3 S5 manual lineage editing | ☐ | |
| @ashwin-v-s | M3 S6 asset README | ☐ | |
| @gaureehatkar | M4 S1 assertion types | ☐ | |
| @gaureehatkar | M4 S2 custom SQL via runner | ☐ | |
| @gaureehatkar | M4 S3 contract enforcement | ☐ | |
| @gaureehatkar | M4 S4 Slack / Teams | ☐ | |
| @gaureehatkar | M4 S5 activity feed + announcements | ☐ | |
| @gaureehatkar | M4 S6 description/tag propagation | ☐ | |
| @gaureehatkar | M4 S7 column-level quality | ☐ | |
| @gaureehatkar | M4 S8 stewardship grant UI | ☐ | |
| @pranav-samal | M5 S1 stale claims corrected | ☑ | `docs/DEMO_SCRIPT.md` step 12, `research/experiments/run.py` docstring, `research/protocol/v1.yaml` header (2026-11-28) |
| @pranav-samal | M5 S2 GT independence audit | ☐ | |
| @pranav-samal | M5 S3 benchmark discriminates | ☐ | |
| @pranav-samal | M5 S4 full 108-run matrix | ☑ | `scripts/run_benchmark_matrix.py` exit 0, 13 cases × 108 runs (2026-11-28) |
| @pranav-samal | M5 S5 `docs/RESULTS_REPORT.md` | ☑ | `docs/RESULTS_REPORT.md` + `research/results/summary.md` (verdict: Inconclusive, no baseline separation) |
| @pranav-samal | M5 S6 browser honesty gate | ☐ | |
| @pranav-samal | M5 S7 demo run-through | ☐ | |

---

## 8. The one command block per owner (before opening a PR)

```bash
# everyone
python -m pytest -q
python -m ruff check backend/app scripts
python scripts/check_openapi_drift.py
python scripts/check_ui_claims.py
python scripts/db/check_migrations.py
cd frontend && npm run build && npx vitest run && cd ..

# M5 only, additionally
python research/experiments/run.py --protocol research/protocol/v1.yaml
cd frontend && npx playwright test && cd ..
```

A PR is mergeable only when that block is green on the branch **and** the step it implements is ticked in §7 with its evidence.

---

## 9. Appendix — 2026-11-14 connection runbook (recovered from `origin/main`)

> Kept verbatim from the incoming `origin/main` version of this file (headings demoted one level) so the merge loses nothing. It is **historical**: its 2026-11-14 status table is superseded by the 2026-11-28 audit in §2, its §1 provisioning items are done, and its §3 UI-copy items are covered by §4.

**Last measured:** 2026-11-14  
**Who does what:** this document is split by owner so each person only reads their section.

---

### Measured state (2026-11-14)

| Thing | Status | Evidence |
|---|---|---|
| App Postgres DB (Supabase) | ✅ Connected | `scripts/test_connection.py` PASSED, PostgreSQL 17.6, 103 datasets, 26 import runs, 11 workspaces, `DATABASE_URL` set in Vercel Production |
| Postgres *source* connector | ❌ Never added | `source_connection = 0`, `sync_job = 0`, `GET /api/v1/sources → []`, `/sources/health → {"sources":[],"count":0}` |
| GitHub App | ❌ Not configured | `GET /integrations/github/status → {"configured":false}`, all 6 `GITHUB_APP_*` env vars missing, `GET /connections → 503` |

---

### §1 — Jatin (M1): Platform secrets + redeploy

**What you own:** Vercel project, environment variables, redeploy.

#### S0 — Right now (no code changes needed)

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

### §2 — Anushka (M2): Postgres source + GitHub App registration

**What you own:** both connection flows. The backend API is complete — this is provisioning.

#### Part A — Add a Postgres source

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

#### Part B — Register the GitHub App (provisioning only, no code changes)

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

### §3 — Gauree (M4): UI copy fixes

**What you own:** `frontend/app.js` Sources + Integrations screens.

#### Fix 1 — Sources screen: remove stale limitation notice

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

#### Fix 2 — Sources screen: show /sources/{id}/runs

Add a "Sync history" section that calls `GET /api/v1/sources/{id}/runs` and renders the last N sync rows (started_at, status, assets_discovered, duration_ms, error_message).

#### Fix 3 — Integrations screen: GitHub status card

Replace the generic failure when `/connections` returns 503 with a proper status card:

```js
// Call GET /api/v1/integrations/github/status
// If configured: false → show "Not configured" with a "Set up" link to docs
// If configured: true  → show "Ready to connect" and the Connect button
// Never claim GitHub is connected until configured:true AND at least one connection row
```

Right now `configured: false` causes the page to show a raw API error. The card should instead say: **"GitHub App not configured — ask your platform admin to add the six GITHUB_APP_* environment variables"** with a link to `docs/GITHUB_REPOSITORY_CONNECTOR.md`.

#### Fix 4 — Integrations screen: query-log scope gate

The `postgres_query_log` import kind is in the backend but **must be hidden** until the workspace owner explicitly enables it. Add a toggle in Source settings:

> ☐ Enable query-log capture (requires elevated grant — read docs before enabling)

When unchecked (default), `postgres_query_log` does not appear in the Import metadata file type dropdown. When checked, it appears with the disclaimer: *"Query-log lineage is POSSIBLE evidence from past SQL text, not proof of execution."*

---

### §4 — Summary of open actions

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
