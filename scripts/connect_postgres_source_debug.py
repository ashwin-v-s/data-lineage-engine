"""Debug version — prints full response body for each step."""
from dotenv import load_dotenv
from pathlib import Path
load_dotenv(Path(__file__).parent.parent / ".env")

import json, os, sys
import httpx

BASE_URL = os.getenv("KAIROS_API_URL", "http://localhost:8000")
TOKEN    = os.getenv("KAIROS_TEST_USER_TOKEN", "")
if not TOKEN:
    token_file = Path(__file__).parent.parent / ".token"
    if token_file.exists():
        TOKEN = token_file.read_text().strip()

HEADERS = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}

SOURCE = {
    "name": "kairos-supabase-demo",
    "source_kind": "postgresql",
    "host": os.getenv("DEMO_PG_HOST", "aws-0-ap-south-1.pooler.supabase.com"),
    "port": int(os.getenv("DEMO_PG_PORT", "6543")),
    "dbname": os.getenv("DEMO_PG_DBNAME", "postgres"),
    "user": os.getenv("DEMO_PG_USER", "postgres.tkvzafrcszdtyeewfhig"),
    "password": os.getenv("DEMO_PG_PASSWORD", "kairosenginepass123"),
    "schema_name": os.getenv("DEMO_PG_SCHEMA", "public"),
}

def call(method, path, **kw):
    url = BASE_URL + path
    r = httpx.request(method, url, headers=HEADERS, timeout=60, **kw)
    print(f"  HTTP {r.status_code}")
    try:
        body = r.json()
        print(f"  {json.dumps(body, indent=2)[:800]}")
    except Exception:
        print(f"  {r.text[:400]}")
    return r

print("=== Step 1: POST /api/v1/sources ===")
r = call("POST", "/api/v1/sources", json=SOURCE)
if r.status_code != 200:
    print("FAILED at step 1 — stopping"); sys.exit(1)
source_id = r.json()["id"]
print(f"\nSource ID: {source_id}")

print("\n=== Step 2: POST /test ===")
r = call("POST", f"/api/v1/sources/{source_id}/test")

print("\n=== Step 3: POST /discover ===")
r = call("POST", f"/api/v1/sources/{source_id}/discover")

print("\n=== Step 4: GET /sources/health ===")
r = call("GET", "/api/v1/sources/health")

print("\n=== Step 5: GET /sources/{id}/runs ===")
r = call("GET", f"/api/v1/sources/{source_id}/runs")

print("\nDone.")
