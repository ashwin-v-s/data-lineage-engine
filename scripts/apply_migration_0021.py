#!/usr/bin/env python3
"""
Apply migration 0021 (M3 embedding diagnostics)

Usage:
    python scripts/apply_migration_0021.py
"""
import os
import sys
from pathlib import Path

# Add backend to path
backend_path = Path(__file__).parent.parent / "backend"
sys.path.insert(0, str(backend_path))

from app.db import get_db_connection


def apply_migration():
    """Apply migration 0021 to add embedding diagnostics table."""
    migration_file = Path(__file__).parent.parent / "backend" / "migrations" / "0021_m3_embedding_diagnostics.sql"
    
    if not migration_file.exists():
        print(f"❌ Migration file not found: {migration_file}")
        return False
    
    print("=" * 60)
    print("APPLYING MIGRATION 0021")
    print("=" * 60)
    print(f"📄 File: {migration_file}")
    print()
    
    # Read migration SQL
    with open(migration_file, 'r', encoding='utf-8') as f:
        sql = f.read()
    
    print("📋 SQL Preview:")
    print("-" * 60)
    # Show first 500 chars
    preview = sql[:500] + ("..." if len(sql) > 500 else "")
    print(preview)
    print("-" * 60)
    print()
    
    # Connect to database
    print("🔌 Connecting to database...")
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        print("✅ Connected!")
        print()
    except Exception as e:
        print(f"❌ Connection failed: {e}")
        return False
    
    # Execute migration
    print("⚙️  Executing migration...")
    try:
        cur.execute(sql)
        conn.commit()
        print("✅ Migration 0021 applied successfully!")
        print()
        
        # Verify tables exist
        print("🔍 Verifying tables...")
        
        # Check embedding_updated_at column
        cur.execute("""
            SELECT column_name 
            FROM information_schema.columns 
            WHERE table_name = 'dataset' 
              AND column_name = 'embedding_updated_at'
        """)
        if cur.fetchone():
            print("  ✅ dataset.embedding_updated_at column added")
        else:
            print("  ⚠️  dataset.embedding_updated_at column not found")
        
        # Check embedding_diagnostics table
        cur.execute("""
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public' 
              AND table_name = 'embedding_diagnostics'
        """)
        if cur.fetchone():
            print("  ✅ embedding_diagnostics table created")
        else:
            print("  ⚠️  embedding_diagnostics table not found")
        
        print()
        print("=" * 60)
        print("✅ MIGRATION COMPLETE")
        print("=" * 60)
        
        cur.close()
        conn.close()
        return True
        
    except Exception as e:
        conn.rollback()
        print(f"❌ Migration failed: {e}")
        cur.close()
        conn.close()
        return False


if __name__ == "__main__":
    success = apply_migration()
    sys.exit(0 if success else 1)
