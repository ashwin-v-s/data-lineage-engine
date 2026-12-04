import psycopg2
import os

conn = psycopg2.connect(os.getenv('DATABASE_URL'))
cur = conn.cursor()
cur.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename LIKE '%workspace%' ORDER BY tablename")
tables = [r[0] for r in cur.fetchall()]
print("Workspace tables:", tables)
cur.close()
conn.close()
