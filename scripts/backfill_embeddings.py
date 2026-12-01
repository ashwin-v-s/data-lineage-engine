#!/usr/bin/env python3
"""
scripts/backfill_embeddings.py
─────────────────────────────
Generate semantic embeddings for all datasets lacking them.

Usage:
    python scripts/backfill_embeddings.py --dry-run        # Preview only
    python scripts/backfill_embeddings.py --limit 5        # Test with 5 datasets
    python scripts/backfill_embeddings.py                  # Full backfill

Requirements:
    - OPENAI_API_KEY set in .env
    - DATABASE_URL configured
    - Migration 0012 applied (dataset.embedding column exists)

Architecture:
    - Uses OpenAI text-embedding-3-small (1536 dimensions)
    - Embeds: name + schema_name + description
    - Skips rows where embedding already exists
    - Records failures in embedding_failures table
    - Respects workspace_id isolation
"""
import argparse
import os
import sys
from pathlib import Path

# Add backend to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

import psycopg2
from psycopg2.extras import RealDictCursor

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIM = 1536


def get_connection():
    """Get database connection from DATABASE_URL"""
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        print("❌ ERROR: DATABASE_URL not set in .env")
        sys.exit(1)
    
    try:
        conn = psycopg2.connect(db_url)
        return conn
    except Exception as e:
        print(f"❌ ERROR: Could not connect to database: {e}")
        sys.exit(1)


def check_prerequisites(conn):
    """Verify all requirements are met before starting"""
    errors = []
    
    # Check OPENAI_API_KEY
    if not os.getenv("OPENAI_API_KEY"):
        errors.append("OPENAI_API_KEY not set in .env")
    
    # Check pgvector extension
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        if not cur.fetchone():
            errors.append("pgvector extension not installed (run: CREATE EXTENSION vector;)")
    
    # Check embedding column exists
    with conn.cursor() as cur:
        cur.execute("""
            SELECT 1 FROM information_schema.columns 
            WHERE table_schema = 'public' 
              AND table_name = 'dataset' 
              AND column_name = 'embedding'
        """)
        if not cur.fetchone():
            errors.append("dataset.embedding column does not exist (run migration 0012)")
    
    if errors:
        print("❌ Prerequisites not met:")
        for error in errors:
            print(f"   - {error}")
        sys.exit(1)
    
    print("✅ Prerequisites check passed")


def get_embedding(text: str):
    """Generate embedding using OpenAI API"""
    try:
        import openai
    except ImportError:
        print("❌ ERROR: openai package not installed")
        print("   Run: pip install openai")
        sys.exit(1)
    
    client = openai.OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    
    try:
        response = client.embeddings.create(
            model=EMBEDDING_MODEL,
            input=text
        )
        return response.data[0].embedding
    except Exception as e:
        raise RuntimeError(f"OpenAI API error: {e}")


def prepare_text_for_embedding(row):
    """Combine dataset fields into searchable text"""
    parts = []
    
    if row.get('name'):
        parts.append(row['name'])
    
    if row.get('schema_name'):
        parts.append(row['schema_name'])
    
    if row.get('description'):
        parts.append(row['description'])
    
    # Fallback to ID if everything else is empty
    if not parts:
        parts.append(str(row.get('id', 'unknown')))
    
    return ' '.join(parts)


def count_datasets_needing_embeddings(conn):
    """Count datasets without embeddings"""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT COUNT(*) 
            FROM dataset 
            WHERE embedding IS NULL
        """)
        return cur.fetchone()[0]


def fetch_datasets_to_embed(conn, limit=None):
    """Get datasets that need embeddings"""
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        query = """
            SELECT id, name, schema_name, description, workspace_id
            FROM dataset
            WHERE embedding IS NULL
            ORDER BY created_at DESC
        """
        
        if limit:
            query += f" LIMIT {limit}"
        
        cur.execute(query)
        return cur.fetchall()


def update_embedding(conn, dataset_id, embedding_vector):
    """Store embedding for a dataset"""
    embedding_str = '[' + ','.join(map(str, embedding_vector)) + ']'
    
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE dataset
            SET embedding = %s::vector,
                updated_at = NOW()
            WHERE id = %s
        """, (embedding_str, dataset_id))
    
    conn.commit()


def record_embedding_failure(conn, dataset_id, error_message):
    """Record failed embedding attempt"""
    # Create failures table if it doesn't exist
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS embedding_failures (
                id SERIAL PRIMARY KEY,
                dataset_id UUID NOT NULL,
                error_message TEXT NOT NULL,
                failed_at TIMESTAMP NOT NULL DEFAULT NOW(),
                retry_count INT NOT NULL DEFAULT 1
            )
        """)
        
        # Check if failure already recorded
        cur.execute("""
            SELECT retry_count FROM embedding_failures
            WHERE dataset_id = %s
            ORDER BY failed_at DESC
            LIMIT 1
        """, (dataset_id,))
        
        existing = cur.fetchone()
        
        if existing:
            # Update retry count
            cur.execute("""
                INSERT INTO embedding_failures (dataset_id, error_message, retry_count)
                VALUES (%s, %s, %s)
            """, (dataset_id, error_message, existing[0] + 1))
        else:
            # First failure
            cur.execute("""
                INSERT INTO embedding_failures (dataset_id, error_message)
                VALUES (%s, %s)
            """, (dataset_id, error_message))
    
    conn.commit()


def backfill_embeddings(dry_run=False, limit=None):
    """Main backfill logic"""
    print("\n" + "="*60)
    print("EMBEDDING BACKFILL")
    print("="*60)
    
    if dry_run:
        print("🔍 DRY RUN MODE - No changes will be made\n")
    
    conn = get_connection()
    check_prerequisites(conn)
    
    # Count datasets needing embeddings
    total_needed = count_datasets_needing_embeddings(conn)
    print(f"\n📊 Datasets needing embeddings: {total_needed}")
    
    if total_needed == 0:
        print("✅ All datasets already have embeddings!")
        conn.close()
        return
    
    if limit:
        print(f"🎯 Limiting to {limit} datasets (--limit flag)")
    
    # Fetch datasets
    datasets = fetch_datasets_to_embed(conn, limit)
    print(f"📦 Processing {len(datasets)} datasets...\n")
    
    if dry_run:
        print("Preview of datasets to be embedded:")
        for i, row in enumerate(datasets[:5], 1):
            text = prepare_text_for_embedding(row)
            print(f"{i}. {row['name']} ({row['id']})")
            print(f"   Text: {text[:100]}...")
        
        if len(datasets) > 5:
            print(f"   ... and {len(datasets) - 5} more")
        
        print(f"\n✅ Dry run complete. Run without --dry-run to apply.")
        conn.close()
        return
    
    # Process each dataset
    success_count = 0
    failure_count = 0
    
    for i, row in enumerate(datasets, 1):
        dataset_id = row['id']
        name = row['name'] or 'unnamed'
        
        try:
            # Prepare text
            text = prepare_text_for_embedding(row)
            
            # Generate embedding
            print(f"[{i}/{len(datasets)}] Embedding: {name}...", end=' ', flush=True)
            embedding = get_embedding(text)
            
            # Store embedding
            update_embedding(conn, dataset_id, embedding)
            
            print("✅")
            success_count += 1
            
        except Exception as e:
            print(f"❌ Error: {str(e)[:50]}...")
            record_embedding_failure(conn, dataset_id, str(e))
            failure_count += 1
    
    conn.close()
    
    # Summary
    print("\n" + "="*60)
    print("SUMMARY")
    print("="*60)
    print(f"✅ Successfully embedded: {success_count}")
    print(f"❌ Failed: {failure_count}")
    
    if failure_count > 0:
        print(f"\n⚠️  {failure_count} datasets failed to embed.")
        print("   Old embeddings preserved. Check embedding_failures table.")
    
    print("\n✅ Backfill complete!")


def main():
    parser = argparse.ArgumentParser(
        description="Generate semantic embeddings for datasets",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python scripts/backfill_embeddings.py --dry-run        # Preview
  python scripts/backfill_embeddings.py --limit 5        # Test with 5
  python scripts/backfill_embeddings.py                  # Full backfill

Requirements:
  - OPENAI_API_KEY in .env
  - DATABASE_URL configured
  - Migration 0012 applied
        """
    )
    
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Preview changes without applying them'
    )
    
    parser.add_argument(
        '--limit',
        type=int,
        help='Limit number of datasets to process (for testing)'
    )
    
    args = parser.parse_args()
    
    try:
        backfill_embeddings(dry_run=args.dry_run, limit=args.limit)
    except KeyboardInterrupt:
        print("\n\n⚠️  Interrupted by user")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ Fatal error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
