"""Check row counts in all key tables."""
from dotenv import load_dotenv
from pathlib import Path
load_dotenv(Path(__file__).parent.parent / ".env")

import os, psycopg2
from psycopg2.extras import RealDictCursor

tables = [
    "dataset", "column_record", "evidence", "lineage_edge",
    "edge_temporal_version", "raw_event", "import_run",
    "execution_run", "job",
    "source_connection", "sync_job",
]

print("DB row counts (superuser direct connection):")
print("-" * 40)
conn = psycopg2.connect(os.environ["DATABASE_URL"])
conn.set_session(readonly=True)
with conn.cursor(cursor_factory=RealDictCursor) as cur:
    for table in tables:
        try:
            cur.execute(f"SELECT COUNT(*)::int AS n FROM {table}")
            n = cur.fetchone()["n"]
            print(f"  {table:<30} {n:>6}")
        except Exception as e:
            print(f"  {table:<30}  MISSING or ERROR: {e}")
            conn.rollback()
conn.close()
print("-" * 40)
print("DB connection: OK")
