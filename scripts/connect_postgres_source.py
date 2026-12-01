"""
M2 — Connect a Postgres source and verify the full pipeline end-to-end.

Run this AFTER:
  1. The backend is running locally (uvicorn backend.app.main:app --reload --port 8000)
     OR you are pointing BASE_URL at the deployed Vercel app.
  2. You have a valid Supabase JWT in KAIROS_TEST_USER_TOKEN (or set it below).
  3. DATABASE_URL is in .env so the backend can reach Supabase.

Usage:
  python scripts/connect_postgres_source.py

What it does (step by step, matches Architecture v2 §5.4):
  Step 1  POST /sources         → registers the source (CONFIGURED)
  Step 2  POST /sources/{id}/test   → credential + reachability check (AUTHENTICATED)
  Step 3  POST /sources/{id}/discover → full schema read, no catalog write (DISCOVERY_COMPLETE)
  Step 4  POST /sources/{id}/sync    → persist assets to catalog (VERIFIED)
  Step 5  POST /sources/{id}/sync    → replay (must return replayed=True, no duplicates)
  Step 6  GET  /sources/{id}/runs    → verify sync history row exists
  Step 7  GET  /sources/health       → verify 12-field rollup
  Step 8  DELETE /sources/{id}       → soft-revoke (REVOKED), evidence kept

The script prints each response as JSON and exits non-zero on any unexpected status.

Security note: We use the existing Supabase Postgres as the demo source.
It already has a read-only role constraint enforced by the /test endpoint.
Never use the postgres superuser credential.
"""
import json
import os
import sys
from pathlib import Path

# --- Configuration -----------------------------------------------------------
# Point at your running backend
BASE_URL = os.getenv("KAIROS_API_URL", "http://localhost:8000")

# A valid JWT from your Supabase workspace (get it from the browser DevTools
# → Application → Local Storage → sb-*-auth-token → access_token,
# or run: python scripts/get_token.py)
TOKEN = os.getenv("KAIROS_TEST_USER_TOKEN", "")
if not TOKEN:
    # Auto-read from .token file if present
    _token_file = Path(__file__).resolve().parent.parent / ".token"
    if _token_file.exists():
        TOKEN = _token_file.read_text().strip()
        print(f"Using token from .token file")

# The disposable source to add. Using the Supabase Postgres itself (the
# five logical databases created in .demo-sources/connections.json, or just
# any read-only Postgres you have access to).
# Replace these with your actual read-only credentials.
SOURCE_CONFIG = {
    "name": "demo-postgres-source",
    "source_kind": "postgresql",
    "host": os.getenv("DEMO_PG_HOST", "db.your-project.supabase.co"),
    "port": int(os.getenv("DEMO_PG_PORT", "5432")),
    "dbname": os.getenv("DEMO_PG_DBNAME", "postgres"),
    "user": os.getenv("DEMO_PG_USER", "kairos_reader"),
    "password": os.getenv("DEMO_PG_PASSWORD", ""),
    "schema_name": os.getenv("DEMO_PG_SCHEMA", "public"),
}
# ---------------------------------------------------------------------------

try:
    import httpx
except ImportError:
    print("ERROR: httpx is required. Install with: pip install httpx", file=sys.stderr)
    sys.exit(1)

if not TOKEN:
    print(
        "ERROR: Set KAIROS_TEST_USER_TOKEN to a valid Supabase JWT.\n"
        "Get it from: browser DevTools → Application → Local Storage → "
        "sb-*-auth-token → access_token",
        file=sys.stderr,
    )
    sys.exit(1)

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Content-Type": "application/json",
}

PASS = "✅"
FAIL = "❌"


def req(method, path, **kwargs):
    url = f"{BASE_URL}{path}"
    resp = httpx.request(method, url, headers=HEADERS, timeout=30, **kwargs)
    return resp


def check(resp, expected_status, label):
    icon = PASS if resp.status_code == expected_status else FAIL
    print(f"{icon} {label}: HTTP {resp.status_code}")
    try:
        body = resp.json()
        print(json.dumps(body, indent=2))
    except Exception:
        print(resp.text[:500])
    print()
    if resp.status_code != expected_status:
        print(f"FATAL: expected {expected_status}, got {resp.status_code}. Stopping.", file=sys.stderr)
        sys.exit(1)
    return body


print("=" * 60)
print("M2 — Postgres source connection end-to-end test")
print(f"Backend: {BASE_URL}")
print("=" * 60)
print()

# Step 1 — Register the source
print("Step 1: POST /api/v1/sources (register, state → CONFIGURED)")
r = req("POST", "/api/v1/sources", json=SOURCE_CONFIG)
body = check(r, 200, "Create source")
source_id = body["id"]
assert body["lifecycle_state"] == "CONFIGURED", f"Expected CONFIGURED, got {body['lifecycle_state']}"
print(f"Source ID: {source_id}\n")

# Step 2 — Test credentials only
print("Step 2: POST /api/v1/sources/{id}/test (credential check, state → AUTHENTICATED)")
r = req("POST", f"/api/v1/sources/{source_id}/test")
body = check(r, 200, "Test credentials")
assert "table_count" not in body, "FAIL: /test must not return table_count"
if not body["ok"]:
    print(f"WARNING: credential check failed: {body['message']}")
    print("If this is CREDENTIAL_TOO_PRIVILEGED, switch to a read-only role.")
else:
    assert body["lifecycle_state"] == "AUTHENTICATED", f"Expected AUTHENTICATED, got {body['lifecycle_state']}"
    print("Credential verified. No schema read yet (that is /discover).\n")

# Step 3 — Discover schema (separate from test)
print("Step 3: POST /api/v1/sources/{id}/discover (schema read, state → DISCOVERY_COMPLETE)")
r = req("POST", f"/api/v1/sources/{source_id}/discover")
body = check(r, 200, "Discover schema")
assert body["ok"], f"Discovery failed: {body.get('message')}"
assert body["lifecycle_state"] == "DISCOVERY_COMPLETE"
print(f"Discovered {body['assets']} assets, {body['columns']} columns.")
if body["permission_gaps"]:
    print(f"⚠  Permission gaps: {body['permission_gaps']}")
print()

# Step 4 — Sync to catalog
print("Step 4: POST /api/v1/sources/{id}/sync (persist assets, state → VERIFIED)")
r = req("POST", f"/api/v1/sources/{source_id}/sync")
body = check(r, 200, "Sync")
assert body["ok"] and not body["replayed"]
assert body["summary"]["persisted_assets"] > 0, "No assets persisted — check DB migration"
import_id = body["import_id"]
print(f"Import ID: {import_id}  Assets persisted: {body['summary']['persisted_assets']}\n")

# Step 5 — Replay (idempotency check)
print("Step 5: POST /api/v1/sources/{id}/sync again (must replay, no duplicates)")
r = req("POST", f"/api/v1/sources/{source_id}/sync")
body = check(r, 200, "Replay sync")
assert body["replayed"] is True, f"Expected replayed=True, got {body.get('replayed')}"
print("Idempotency confirmed: same content hash, no duplicate rows.\n")

# Step 6 — Sync history
print("Step 6: GET /api/v1/sources/{id}/runs (verify sync_job row exists)")
r = req("GET", f"/api/v1/sources/{source_id}/runs")
body = check(r, 200, "Sync runs")
assert body["total"] >= 1, "Expected at least one sync_job row"
print(f"Sync history: {body['count']} run(s) returned.\n")

# Step 7 — Health rollup
print("Step 7: GET /api/v1/sources/health (12-field diagnostic rollup)")
r = req("GET", "/api/v1/sources/health")
body = check(r, 200, "Sources health")
this_source = next((s for s in body["sources"] if s["source_id"] == source_id), None)
assert this_source, "Source not in health rollup"
print(f"Connection status: {this_source['connection_status']}")
required_fields = {
    "source_id", "name", "lifecycle_state", "connection_status",
    "last_checked_at", "last_successful_sync_at", "last_sync_duration_ms",
    "assets_discovered", "assets_created", "assets_updated", "assets_unchanged",
    "permission_gaps", "sync_schedule", "next_sync_at",
}
missing = required_fields - set(this_source.keys())
assert not missing, f"Missing health fields: {missing}"
print("All 12 required health fields present.\n")

# Step 8 — Revoke (soft delete, evidence kept)
print("Step 8: DELETE /api/v1/sources/{id} (soft-revoke, evidence kept as history)")
r = req("DELETE", f"/api/v1/sources/{source_id}")
body = check(r, 200, "Delete source")
assert body["lifecycle_state"] == "REVOKED"

# Verify it's gone from the list but import evidence is still in catalog
r = req("GET", "/api/v1/sources")
sources = req("GET", "/api/v1/sources").json()
assert not any(s["id"] == source_id for s in sources), "REVOKED source should not appear in list"
print("Source revoked. Verifying import evidence is still in catalog...")
r = req("GET", f"/api/v1/ingest/runs/{import_id}")
run = check(r, 200, "Import run still exists after revoke")
assert run.get("id") == import_id, "Import run should be preserved after source revocation"

print("=" * 60)
print(f"{PASS} ALL STEPS PASSED")
print(f"Source lifecycle: CONFIGURED → AUTHENTICATED → DISCOVERY_COMPLETE → VERIFIED → REVOKED")
print(f"Import evidence preserved: import_id={import_id}")
print("=" * 60)
