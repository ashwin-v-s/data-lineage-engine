# Kairos — Remaining Work by Owner (tagged)

**Purpose:** one page that tells each of the five owners exactly what is still missing for 100 % completion, where the proof is, and how the item will be verified as done. Created 2026-11-28 after a full repository scan; supersedes the "gap" tables in `docs/handouts/*` wherever those tables describe work that has since shipped.

**Team (5):** M1 @Jat-in32006 · M2 @AnaaMorr · M3 @ashwin-v-s · M4 @gaureehatkar · M5 @pranav-samal — per `.github/CODEOWNERS` and `docs/TEAM_GUIDE.md` §4a.

---

## 0. What was re-measured today (so nobody re-does closed work)

| Check | Command | Result |
| --- | --- | --- |
| Backend suite | `python -m pytest -q` | **886 passed, 83 skipped**, exit 0 |
| Frontend suite | `cd frontend && npx vitest run` | **14 files / 157 tests passed**, exit 0 |
| Production | `GET https://data-lineage-engine-5i2x.vercel.app/healthz` | **200** |
| Real research run | `python research/experiments/run.py` (no `--plumbing`) | **works**: 13 benchmark cases, artifact `research/results/result_real_mcar0_seed1.json` |

Nothing below is a broken test. Everything below is **missing scope** or a **stale claim**.

### Closed since the handouts were written — do not rebuild

- **M1:** migrations 0001–0019 applied; 51 tables verified; RLS 47/47; members/roles, invitations, API keys, webhooks, workspace audit, metadata rollback, Vercel production deploy, Supabase `pg_cron` freshness schedule.
- **M2:** connector lifecycle states + `next_sync_at`/`sync_cursor` (`0010`), `GET /sources/health` (12 fields), `GET /sources/{id}/runs`, `/test` vs `/discover` split, signed OpenLineage webhook with replay dedupe, dbt `run_results.json` adapter, PostgreSQL query-log parser (`ingestion/postgres_query_log.py`, wired as an ingest kind), GitHub App browse/preview/import.
- **M3:** edge evidence inspector, evidence explorer, four-state wording, bitemporal/time-travel reads, capability-gated tabs, catalog pagination + truncation, canonical identity lookup, client-side PNG/SVG/JSON lineage export, Activity + Relationships tabs, pgvector column/index/route.
- **M4:** freshness `PAUSED` state and `evaluation_schedule`/`paused` columns, scheduled evaluations, quality assertions + scorecard + Trust Center, incidents with timeline/assignment/comments, glossary/domains/data products/contracts, all 7 in-app notification types, full Trust Center UI.
- **M5:** 13 benchmark case files (W01–W13), all six loss mechanisms (`research/missingness/additional_mechanisms.py`), working `run_real()`, protocol decision fields resolved, 45 % coverage floor in CI, static claim-vs-request gate (`scripts/check_ui_claims.py`).

---

## 0b. Closed in the 2026-11-28 completion pass

| Item | Evidence |
| --- | --- |
| M5 real matrix executed on all 13 committed cases (108 runs) | `scripts/run_benchmark_matrix.py` exit 0; `research/results/summary.md` |
| M5 verdict no longer overstates the result | summary now reports `Cases: 13`, `Overall verdict: Inconclusive`, and an explicit "no baseline separation" line |
| M5 findings report written | `docs/RESULTS_REPORT.md` (measured tables, K1–K8, limitations, claim status) |
| M5 stale claims corrected | `docs/DEMO_SCRIPT.md` step 12, `research/experiments/run.py` module docstring, `research/protocol/v1.yaml` header |
| Plumbing record no longer competes with the real run | `docs/BENCHMARK_RESULTS.md` now points at `docs/RESULTS_REPORT.md` |
| M1-2 named `data:preview` permission (owner/admin only, never an edit role) | `backend/app/api/routes/membership.py`; `tests/test_data_preview_permission.py` (5 cases) |
| M1-2 reviewed read-only query runner | `backend/app/services/readonly_query.py`; `tests/test_readonly_query.py` (13 cases: rejects DML/DDL/chaining/comments, read-only session, row cap) |
| M1-2 / M4-1 custom SQL assertions execute instead of returning 501 | `backend/app/api/routes/quality.py`; `tests/test_quality_governance.py` |
| M1-3 catalog entitlement on stewardship approval (backend half) | `backend/migrations/0020_stewardship_grants.sql`; `backend/app/services/asset_access.py`; approval inserts an `ACTIVE` `SOURCE_PREVIEW` grant + `audit_event`; `GET /stewardship/grants`, `POST /stewardship/grants/{id}/revoke`; grantee may run reviewed source preview for that asset; `tests/test_stewardship_grants.py` (5 cases) |

Still open from M5: benchmark discrimination (new cases), machine-verified or explicitly independent ground truth, and the signed-in browser honesty gate.

---

## 1. M1 — @Jat-in32006 · identity, platform, deployment

> Your gates are green: signup, workspace isolation, migrations, deployment, API keys, webhooks, rollback. Three items remain, one of them is a demo action rather than code.

| # | Pri | What is still missing | Where the gap is | Done when |
| --- | --- | --- | --- | --- |
| M1-1 | **P0** | **MCP server / agent access.** No MCP surface exists: `grep -rli mcp backend/app frontend/src scripts` returns nothing. Competitors (DataHub, OpenMetadata, Atlan, Alation) ship one. | Nothing to point at — new `backend/app/mcp/` (or `api/mcp.py`) | A read-only MCP tool set over search, asset detail, lineage, impact and quality, authenticated by the existing API keys; a keyless call returns 401 and a keyed call lists real assets |
| M1-2 | **P0** | **Reviewed read-only query runner + `data:preview` grant.** `backend/app/api/routes/quality.py:120,156` returns `supported: false` / HTTP 501: *"no reviewed data:preview grant or isolated source-query runner"*. Without it no executed quality exists (M4-1). | Permission model in `backend/app/auth.py`; no `data:preview` scope is defined anywhere | A named `data:preview` grant exists, is checked server-side, and a parameterised read-only query executes under it; a caller without the grant gets 403, and the runner cannot write |
| M1-3 | P2 | **Stewardship approval → catalog entitlement (backend done; UI open).** An approved access request now creates an auditable, revocable `SOURCE_PREVIEW` grant for the requester (migration 0020) and the reviewed runner honours it. This is a Kairos catalog entitlement only: it never issues a `GRANT` in the source warehouse, which still needs that source's own admin. Migration 0020 must be applied before the grant path is live; until then approval returns an explicit `grant_note` and records no grant. The M4 UI half (approve button → visible grant state) is still open as M4-7. | `backend/migrations/0020_stewardship_grants.sql`; `backend/app/api/routes/stewardship.py`; `backend/app/services/asset_access.py` | Approving a request in the UI shows the resulting grant and revoke control |
| M1-4 | Gate | **Two-real-user browser walkthrough.** Proven at DB and API level (`verify_workspace_isolation.py`, workspace-scope tests) but never performed in a browser with two provisioned Supabase accounts. | `docs/DEMO_1_SIGNIN_WORKSPACE_ISOLATION.md` §"only step that still needs a human" | Sign in as user B, show an empty/different workspace, switch back; screenshot attached to that doc |

**Verify:** `pytest -q tests/test_auth_workspace.py tests/test_membership_api.py tests/test_workspace_admin_routes.py`, plus the new MCP + grant tests.

---

## 2. M2 — @AnaaMorr · connectors and ingestion

> The pipeline is real: preview/commit/idempotent replay, source lifecycle, 12-field health, signed OpenLineage, dbt run-results, query-log parser. What is missing is **breadth** and **live proof**.

| # | Pri | What is still missing | Where the gap is | Done when |
| --- | --- | --- | --- | --- |
| M2-1 | **P0** | **Connector breadth.** Still 4 import formats + one PostgreSQL source, against 130–150+ in the comparison set. Required: Snowflake, BigQuery, Redshift, Databricks, dbt Cloud, Airflow, Looker, Tableau, Power BI, Kafka, S3, Glue, Synapse, Fabric. `grep -rli "mlflow\|rag_trace\|profiler" ingestion` → nothing (MLflow/RAG/profiler are also absent, see M2-5). | `ingestion/` has only `dbt/`, `metadata_graph/`, `openlineage/`, `sql/`, `static_files/`, `postgres_source.py`, `postgres_query_log.py` | At least Snowflake, BigQuery, dbt Cloud and Airflow adapters behind the existing `source_connection` contract, each with a fixture-backed test and one live connect→discover→preview→sync→catalog readback |
| M2-2 | **P0** | **The live PostgreSQL source has never been exercised.** `source_connection` count = 0; it needs a reachable PG source plus `KAIROS_TOKEN_ENCRYPTION_KEY`. | Feature inventory §3 — status **Blocked** | A real source is created, tested (credential-only), discovered, previewed and synced; rows read back through `/catalog`; `kairos_reader` (non-superuser, no write grants) is enforced |
| M2-3 | P1 | **GitHub is user-initiated only.** `docs/GITHUB_REPOSITORY_CONNECTOR.md:32`: automatic background sync and refresh cursors are not implemented; App credentials/installation are also absent, so the demo cannot connect a repo. | `integrations.py` + missing App secrets | A scheduled refresh imports only new commits; the Connect GitHub button works with a real installation |
| M2-4 | P1 | **Incremental-sync proof.** The columns exist (`sync_cursor`, `next_sync_at`) and the five modes are documented, but no test proves a second sync imports only deltas, and no scheduler drives `/sync` (D12). | `sources.py:754` `sync_source` | A second sync reports created/updated/unchanged/deleted with no full rescan; one idempotent re-run test; a durable job record per scheduled run |
| M2-5 | P1 | **Demo-required adapters.** MLflow training lineage, RAG trace, and profiler runs have no adapter at all. PostgreSQL query-log capture exists as a parser and an ingest kind — verify the owner-granted scope checkbox is visible and that edges land as `POSSIBLE` with the never-proves sentence. | `ingestion/` (absent) / `postgres_query_log.py` (present) | Each source ships with its best-attainable state and its "never proves" sentence; a real MLflow run and one RAG trace produce labelled evidence |
| M2-6 | P1 | **Warehouse query-log usage analytics.** Only UI opens are counted (`asset_engagement`); nothing ranks by warehouse executions or distinct users. | Depends on M2-1/M2-5 | An imported query log ranks assets by executions and distinct users, labelled as query-log derived |

**Verify:** `pytest -q tests/test_ingest_pipeline.py tests/test_ingest_openlineage_route.py tests/test_sources*.py`, then the live connect→sync→readback run recorded in the PR.

---

## 3. M3 — @ashwin-v-s · catalog, lineage, evidence, search

> The differentiator is shipped: every edge opens stored evidence, states follow the four verbatim wordings, time travel works, tabs are capability-gated. Three capability items and one polish item remain.

| # | Pri | What is still missing | Where the gap is | Done when |
| --- | --- | --- | --- | --- |
| M3-1 | **P0** | **Semantic search is coded but not live.** `GET /api/v1/search/hybrid` degrades honestly (503 for `mode=semantic`, keyword fallback for `mode=hybrid`), but there is no `OPENAI_API_KEY` in `.env` and **0 embeddings**. The backfill script exists (`scripts/backfill_embeddings.py`). | `backend/app/api/routes/vector_search.py`, migration `0012` | Key provided, `scripts/backfill_embeddings.py` run, a metadata-change re-embed path, and a keyword/semantic/hybrid control with a "why this matched" label; then the claim changes from "keyword" to "hybrid" |
| M3-2 | P1 | **Saved searches and collections.** No `saved_search` or collection table/route; users can star assets but cannot save a query or share a curated set. | `grep -rli saved_search` → nothing | Persisted saved queries per workspace + collections with membership-scoped sharing, plus UI entry points |
| M3-3 | P2 | **Manual lineage editing with audit.** No no-code edge creation; every edge today is imported or derived. | `lineage.py` has read routes only | Create/edit an edge as `MANUAL` provenance, with who/when and an audit entry; never rendered as runtime-observed |
| M3-4 | P2 | **Asset README / rich documentation** beyond the 500-character description. | `metadata.py` description field | Longer, versioned documentation on the asset profile with the existing version/rollback path |

**Cross-stream:** review the MCP tool contracts with @Jat-in32006 (M1-1) — the tool schemas must match your route shapes.

**Verify:** `pytest -q tests/test_hybrid_search*.py tests/test_lineage_evidence_api.py tests/test_catalog_limits.py`, `python scripts/check_ui_claims.py`, and one browser request per new screen.

---

## 4. M4 — @gaureehatkar · governance, quality, shell

> Governance is substantially shipped (freshness with `PAUSED`, scheduler, incidents, quality scorecard, glossary/domains/products/contracts, notifications, Trust Center). What remains is the half that **executes** or **reaches** people.

| # | Pri | What is still missing | Where the gap is | Done when |
| --- | --- | --- | --- | --- |
| M4-1 | **P0** | **Executed data quality.** Assertions are metadata-only; `quality.py:156` returns 501 for custom SQL, and volume, column-value and anomaly assertion types do not exist. Depends on M1-2's reviewed read-only runner and `data:preview`. | `backend/app/api/routes/quality.py` | Volume/row-count, column-value, custom-SQL (parameterised, read-only) and anomaly assertions each execute, store a `quality_result`, and a failure raises exactly one incident |
| M4-2 | P1 | **Data contract enforcement.** Contracts and clause→assertion links are stored; nothing evaluates them, so there is no `MONITOR`/`WARN`/`BLOCK` outcome and no contract health verdict. | `governance/products/{id}/contracts`, `contracts/{id}/assertions` | A contract v1→v2 shows an enforcement verdict derived from assertion results, with the enforcement mode visible on the asset |
| M4-3 | P1 | **Slack / Teams notification channels.** All 7 in-app types exist; delivery is email + in-app only. | `backend/app/services/` notification delivery | A workspace channel with signed delivery and per-event routing, proven by one real send |
| M4-4 | P1 | **Activity feed and announcements.** No workspace-wide change feed or scheduled announcement; `audit_event` is readable per asset only. | `audit.py` / shell | A read model over `audit_event` plus announcement records, visible in the shell |
| M4-5 | P1 | **Description/tag propagation along lineage.** PII propagates with evidence; descriptions and tags do not. Must be opt-in, with provenance and rollback. | `governance/classifications/propagate` is the pattern to copy | Propagation proposes downstream description/tag changes as evidence, is idempotent, and can be rolled back |
| M4-6 | P2 | **Column-level quality results and a per-column scorecard.** | `quality_result` is assertion-level | Per-column results rendered on the asset profile, gated by capability |
| M4-7 | P2 | **Stewardship approval UI → real grant** (the UI half of M1-3). | Stewardship view | Approve/reject drives the grant path and shows the resulting access state |

**Verify:** `pytest -q tests/test_freshness*.py tests/test_incidents.py tests/test_quality*.py tests/test_notifications*.py`, `cd frontend && npx vitest run`, plus the acknowledgement → resolution browser path.

---

## 5. M5 — @pranav-samal · research integrity and demo honesty

> The machinery is now real (13 cases, 6 loss mechanisms, working `run_real`, 45 % coverage floor, static claim gate). What is missing is the **findings** and the **product-level honesty gate** — and two documents still say the opposite of the truth.

| # | Pri | What is still missing | Where the gap is | Done when |
| --- | --- | --- | --- | --- |
| M5-1 | **P0** | **No research findings.** All committed `research/results/*` artifacts are `PLUMBING` runs on the 8-unit `w03_case_when` mock, and `docs/BENCHMARK_RESULTS.md` is explicitly "PLUMBING Evidence Only". A real 0 %-loss run now works, but it proves nothing: proposed **and B2/B3/B4/B5 all score `committed_accuracy = 1.0`** at 13 cases — the current cases cannot separate the engine from trivial baselines. | `research/results/`, `docs/BENCHMARK_RESULTS.md`, `docs/RESULTS_REPORT.md` (absent) | The full matrix (13 cases × 6 mechanisms × levels 0/10/30/50/70/90 × seeds) run through `run_real()`, with results that actually separate predictors; `docs/RESULTS_REPORT.md` carries the table, the K1–K8 verdict (Supported / Inconclusive / Rejected) and the limitation that 0 %-loss ties are uninformative |
| M5-2 | **P0** | **Ground truth is human-derived.** `research/ground_truth/provider.py:36` still raises `NotImplementedError`; `run_real()` uses `ReferenceInterpreterProvider` with human-written propagation maps and says so in its artifact (`ground_truth_note`, RESEARCH_LOG R-01). | `research/ground_truth/` | Either a machine-checked provider, or an explicit, prominently stated limitation plus a per-case independence argument; the placement is defensible and the same finding is not claimed as independent validation |
| M5-3 | P1 | **No browser-level honesty gate.** `scripts/check_ui_claims.py` is a static path check; `frontend/e2e` is backend-free (3 specs, `shell.smoke` avoided auth and data by design). Nothing fails when a screen says "catalog"/"live" after zero authenticated requests, or when a second provenance banner appears. | `frontend/e2e/`, `.github/workflows/e2e.yml` | A signed-in Playwright walk of every nav view against the deployed URL that asserts: every claimed number came from a successful call, exactly one provenance banner, a forced API failure shows an error and never a fixture, and no numeric confidence is rendered |
| M5-4 | P1 | **Stale claims in your own documents.** `docs/DEMO_SCRIPT.md:219` still says *"there is no deployed URL — Vercel deployment is pending"* and *"`run_real()` is not yet wired"*; `research/experiments/run.py`'s module docstring says *"REAL MODE … Not yet fully wired"*; `research/protocol/v1.yaml`'s header still says *"Status: PARTIAL — team fields still TBD"* although only the three run-time environment fields remain `TBD`. | the three files above | Each file states today's truth; `DEMO_SCRIPT` pre-conditions match the deployed app; protocol header reflects resolved decision fields and the auto-filled runtime fields |

**Verify:** `python research/experiments/run.py` (real mode) produces artifacts with protocol/GT/prediction hashes and git SHA; `python scripts/check_ui_claims.py`; `npx playwright test` against the deployed URL.

---

## 6. External blockers (no code can finish these alone)

| Blocker | Needed by | Effect until provided |
| --- | --- | --- |
| `OPENAI_API_KEY` | M3-1 | Semantic/hybrid search stays keyword-only; the honest 503/fallback stays |
| Reachable PostgreSQL source + `KAIROS_TOKEN_ENCRYPTION_KEY` | M2-2 | Source connector stays `source_connection = 0` |
| GitHub App ID / private key / installation | M2-3 | GitHub stays a reference implementation with no live repo |
| SMTP + `KAIROS_PUBLIC_APP_URL` | M4 invitations | Invite routes exist; no email is delivered |
| Slack/Teams app credentials | M4-3 | In-app + email notifications only |
| Warehouse credentials (Snowflake/BigQuery/Databricks/BI) | M2-1, M2-6 | Adapters can be built and fixture-tested, but not proven live |

Put secrets in the ignored `.env` or Sites → Secrets — never in chat, code, screenshots or `docs/`.

---

## 7. Definition of 100 % (all five owners)

1. Every P0 above is either shipped and demonstrated, or written out of scope in `docs/DECISION_LOG.md` with a reason and an owner. No silent omissions.
2. A real signed-in session on `https://data-lineage-engine-5i2x.vercel.app` walks signup → import → catalog → edge evidence → freshness breach → incident → resolution, with `LIVE`/`IMPORTED`/`DEMO FIXTURE` correct at each step and one banner per screen.
3. `pytest -q`, `npx vitest run`, `npx playwright test`, `check_openapi_drift.py`, `check_ui_claims.py`, `db/check_migrations.py` and the new honesty gate are green in CI on the same commit that is deployed.
4. `research/protocol/v1.yaml` has no decision TBDs; `docs/RESULTS_REPORT.md` contains measured numbers with hashes, K1–K8 verdicts, and limitations that a reviewer can reproduce.
5. Every per-person table above has zero open **P0** and each P1 is either done or explicitly re-scoped with a date.
