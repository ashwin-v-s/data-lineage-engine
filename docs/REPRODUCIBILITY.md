# Kairos Reproducibility Guide

> **As-of:** 2026-11-14 · **Main commit:** `8849550` · **Tests:** 1020 passed, 83 skipped

## System Overview
Kairos is a workspace-scoped metadata lineage platform. This guide covers how to run,
test, and verify the system locally and against the shared Supabase deployment.

## Prerequisites
- Python 3.12+
- Node.js v22+
- `.env` configured (copy from `.env.example`, fill DATABASE_URL + SUPABASE_URL)

---

## 1. Quick start

```bash
# Install
pip install -e ".[dev]"

# DB connection check
python scripts/test_connection.py        # must exit 0

# Full offline test suite
python -m pytest -q                      # expect 1020 passed, 83 skipped

# Frontend
npm --prefix frontend ci
npm --prefix frontend run build
npm --prefix frontend test               # expect 155 passed

# Import boundary check
python scripts/check_import_boundaries.py    # import boundaries: ok

# OpenAPI drift check
python scripts/check_openapi_drift.py        # OpenAPI contract unchanged
```

---

## 2. Live tests (require Supabase credentials)

```bash
# Set in .env or environment:
# KAIROS_LIVE_API_TESTS=1
# KAIROS_TEST_USER_TOKEN=<token from scripts/get_test_token.py>

python -m pytest tests/test_live_api.py tests/test_ingest_runs.py \
       tests/test_workspace_scope.py -v
# expect 13+ passed
```

---

## 3. Research pipeline

```bash
# Plumbing run (mock fixture, no ground truth needed)
python research/experiments/run.py --protocol research/protocol/v1.yaml \
       --plumbing --loss-level 0 --seed 1

# Full real benchmark matrix (W01-W13, 6 mechanisms x 6 levels x 3 seeds = 108 runs)
python scripts/run_benchmark_matrix.py

# Results
cat research/results/summary.md
```

---

## 4. Contract Verification Matrix

> **As-of commit:** `8849550` (main, 2026-11-14) — 122 API paths, 1020 tests.

| Route | Method | Purpose | Verified In |
|---|---|---|---|
| `/healthz` | GET | Public liveness probe | `scripts/demo_m5.py` |
| `/api/v1/auth/config` | GET | Public Supabase config | `scripts/demo_m5.py` |
| `/api/v1/health` | GET | Authenticated health + DB | `tests/test_api_v1.py` |
| `/api/v1/catalog` | GET | Workspace asset catalog | `tests/test_live_api.py` |
| `/api/v1/search` | GET | Full-text search | `tests/test_api_v1.py` |
| `/api/v1/assets/{id}` | GET | Asset detail | `scripts/demo_m5.py` |
| `/api/v1/assets/{id}/lineage` | GET | Bitemporal lineage graph | `scripts/demo_m5.py` |
| `/api/v1/assets/{id}/capabilities` | GET | Capability registry | `tests/test_capabilities.py` |
| `/api/v1/assets/{id}/downstream-impact` | GET | Downstream impact | `tests/test_live_api.py` |
| `/api/v1/ingest/preview` | POST | Validate + preview import | `tests/test_ingestion_api.py` |
| `/api/v1/ingest/commit` | POST | Idempotent commit | `tests/test_live_ingestion_storage.py` |
| `/api/v1/ingest/runs` | GET | Import run history | `tests/test_ingest_runs.py` |
| `/api/v1/ingest/openlineage` | POST | OpenLineage event ingest | `tests/test_ingest_openlineage_route.py` |
| `/api/v1/sources` | GET/POST | Source connections | `tests/test_sources_api.py` |
| `/api/v1/sources/{id}/test` | POST | Test connection | `tests/test_sources_api.py` |
| `/api/v1/sources/{id}/sync` | POST | Sync source | `tests/test_sources_routes.py` |
| `/api/v1/governance/slas` | GET/POST | Freshness SLAs | `tests/test_freshness.py` |
| `/api/v1/governance/freshness` | GET | Freshness status | `tests/test_freshness.py` |
| `/api/v1/governance/incidents` | GET | Incidents | `tests/test_incidents.py` |
| `/api/v1/governance/datasets/{id}/evaluate` | POST | Trigger evaluation | `tests/test_freshness.py` |
| `/api/v1/governance/terms` | GET/POST | Glossary terms | `scripts/verify_demo9_10.py` |
| `/api/v1/governance/domains` | GET/POST | Domains | `scripts/verify_demo9_10.py` |
| `/api/v1/governance/products` | GET/POST | Data products | `scripts/verify_demo9_10.py` |
| `/api/v1/governance/classifications` | GET/POST | PII classifications | `scripts/verify_demo9_10.py` |
| `/api/v1/members` | GET | Workspace membership | `tests/test_membership_api.py` |
| `/api/v1/runs/{run_id}/dependency/{src}/{tgt}` | GET | Four-state reasoning | `scripts/demo_m5.py` |
| `/api/v1/audit/{id}/trail` | GET | Audit trail | `tests/test_audit_api_live.py` |

**Qualified statement:**
1020 offline tests pass; live endpoint bodies verified via `test_live_api.py`,
`test_ingest_runs.py`, and `test_workspace_scope.py` against the shared Supabase DB.
Coverage: 45% backend.app (floor enforced in CI).

---

## 5. Research benchmark

- **Cases:** W01–W13 (13 cases, `research/benchmarks/`)
- **Loss mechanisms:** 6 (mcar, operator, dataset, branch, complete_run, correlated)
- **Matrix:** 6 × 6 × 3 seeds = 108 runs
- **Results:** `research/results/summary.json` + `research/results/summary.md`
- **Report:** `docs/RESULTS_REPORT.md`
- **Ground truth:** ReferenceInterpreterProvider (semi-automated — see RESEARCH_LOG.md R-01)

```bash
python scripts/run_benchmark_matrix.py   # runs all 108 cells
python -m pytest tests/test_engine_rules.py tests/test_mcar.py \
       tests/test_protocol_runner.py tests/test_additional_loss_mechanisms.py -q
# expect 99 passed
```
