#!/usr/bin/env python3
"""Quick test to verify database connection works."""
import os
import psycopg2

DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    print("❌ DATABASE_URL not set")
    exit(1)

try:
    conn = psycopg2.connect(DATABASE_URL)
    cur = conn.cursor()
    
    # Count datasets
    cur.execute("SELECT COUNT(*) FROM dataset")
    count = cur.fetchone()[0]
    
    print("=" * 60)
    print("✅ DATABASE CONNECTION SUCCESSFUL!")
    print("=" * 60)
    print(f"📊 Total datasets: {count}")
    print()
    
    # Check embeddings
    cur.execute("SELECT COUNT(*) FROM dataset WHERE embedding IS NOT NULL")
    embedded = cur.fetchone()[0]
    print(f"📦 Datasets with embeddings: {embedded}")
    print(f"⚠️  Datasets needing embeddings: {count - embedded}")
    print()
    
    if embedded == 0:
        print("💡 Ready to run backfill (needs OpenAI credits)")
    else:
        print("✅ Embeddings already exist!")
    
    cur.close()
    conn.close()
    
except Exception as e:
    print("=" * 60)
    print("❌ DATABASE CONNECTION FAILED")
    print("=" * 60)
    print(f"Error: {e}")
    exit(1)
