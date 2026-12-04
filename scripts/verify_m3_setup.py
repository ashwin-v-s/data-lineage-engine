#!/usr/bin/env python3
"""
Verify M3 semantic search setup

Checks:
1. DATABASE_URL is set
2. OPENAI_API_KEY is set
3. Database connection works
4. Migration 0021 is applied
5. Embeddings exist (after backfill)

Usage:
    python scripts/verify_m3_setup.py
"""
import os
import sys
from pathlib import Path

# Add backend to path
backend_path = Path(__file__).parent.parent / "backend"
sys.path.insert(0, str(backend_path))


def check_env_vars():
    """Check required environment variables."""
    print("=" * 60)
    print("CHECKING ENVIRONMENT VARIABLES")
    print("=" * 60)
    
    checks = []
    
    # Check DATABASE_URL
    db_url = os.getenv("DATABASE_URL", "")
    if db_url and "CHANGE_ME" not in db_url and "POOLER_HOST" not in db_url:
        print("✅ DATABASE_URL is set")
        checks.append(True)
    else:
        print("❌ DATABASE_URL is not set or has placeholder values")
        checks.append(False)
    
    # Check OPENAI_API_KEY
    api_key = os.getenv("OPENAI_API_KEY", "")
    if api_key and api_key.startswith("sk-") and "PASTE_YOUR_KEY" not in api_key:
        print(f"✅ OPENAI_API_KEY is set (starts with {api_key[:10]}...)")
        checks.append(True)
    else:
        print("❌ OPENAI_API_KEY is not set or invalid")
        checks.append(False)
    
    print()
    return all(checks)


def check_database():
    """Check database connection and tables."""
    print("=" * 60)
    print("CHECKING DATABASE CONNECTION")
    print("=" * 60)
    
    try:
        from app.db import get_db_connection
        conn = get_db_connection()
        cur = conn.cursor()
        print("✅ Database connection successful")
        print()
        
        # Check migration 0021
        print("Checking Migration 0021...")
        
        # Check embedding_updated_at column
        cur.execute("""
            SELECT column_name 
            FROM information_schema.columns 
            WHERE table_name = 'dataset' 
              AND column_name = 'embedding_updated_at'
        """)
        if cur.fetchone():
            print("  ✅ dataset.embedding_updated_at column exists")
            migration_applied = True
        else:
            print("  ❌ dataset.embedding_updated_at column NOT found")
            print("     Run: python scripts/apply_migration_0021.py")
            migration_applied = False
        
        # Check embedding_diagnostics table
        cur.execute("""
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public' 
              AND table_name = 'embedding_diagnostics'
        """)
        if cur.fetchone():
            print("  ✅ embedding_diagnostics table exists")
        else:
            print("  ❌ embedding_diagnostics table NOT found")
            migration_applied = False
        
        print()
        
        # Check embeddings
        print("Checking Embeddings...")
        cur.execute("SELECT COUNT(*) FROM dataset WHERE embedding IS NOT NULL")
        embedded_count = cur.fetchone()[0]
        
        cur.execute("SELECT COUNT(*) FROM dataset")
        total_count = cur.fetchone()[0]
        
        if embedded_count > 0:
            print(f"  ✅ {embedded_count} of {total_count} datasets have embeddings")
        else:
            print(f"  ⚠️  0 of {total_count} datasets have embeddings")
            print("     Run: python scripts/backfill_embeddings.py")
        
        cur.close()
        conn.close()
        print()
        
        return migration_applied and embedded_count > 0
        
    except Exception as e:
        print(f"❌ Database check failed: {e}")
        print()
        return False


def check_semantic_search():
    """Check if semantic search endpoint works."""
    print("=" * 60)
    print("CHECKING SEMANTIC SEARCH API")
    print("=" * 60)
    
    try:
        import requests
        
        # Try to call semantic search endpoint
        response = requests.get(
            "http://localhost:8000/api/v1/search/hybrid",
            params={"q": "test", "mode": "semantic", "page_size": 1}
        )
        
        if response.status_code == 200:
            print("✅ Semantic search is working (200 OK)")
            print()
            return True
        elif response.status_code == 503:
            print("⚠️  Semantic search returns 503 (not ready)")
            print("   This means embeddings haven't been generated yet")
            print("   Run: python scripts/backfill_embeddings.py")
            print()
            return False
        else:
            print(f"⚠️  Semantic search returned {response.status_code}")
            print()
            return False
            
    except Exception as e:
        print(f"⚠️  Could not check API (backend might not be running): {e}")
        print()
        return False


def main():
    """Run all checks."""
    print()
    print("🔍 M3 SEMANTIC SEARCH VERIFICATION")
    print()
    
    env_ok = check_env_vars()
    db_ok = check_database()
    api_ok = check_semantic_search()
    
    print("=" * 60)
    print("SUMMARY")
    print("=" * 60)
    
    if env_ok and db_ok and api_ok:
        print("✅ ALL CHECKS PASSED - Semantic search is ready!")
        return 0
    elif env_ok and db_ok:
        print("⚠️  Environment and database ready, but embeddings pending")
        print("   Run: python scripts/backfill_embeddings.py")
        return 1
    elif env_ok:
        print("⚠️  Environment ready, database setup pending")
        print("   Run: python scripts/apply_migration_0021.py")
        return 1
    else:
        print("❌ Setup incomplete - check errors above")
        return 1


if __name__ == "__main__":
    sys.exit(main())
