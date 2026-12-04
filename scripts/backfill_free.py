#!/usr/bin/env python3
"""
scripts/backfill_free.py
─────────────────────────────
Generate FREE embeddings for all datasets using Hugging Face.

Usage:
    python scripts/backfill_free.py --dry-run        # Preview only
    python scripts/backfill_free.py --limit 5        # Test with 5 datasets
    python scripts/backfill_free.py                  # Full backfill

Requirements:
    - sentence-transformers library (pip install sentence-transformers)
    - DATABASE_URL configured in .env
    - Migration 0012 applied (dataset.embedding column exists)

Architecture:
    - Uses FREE Hugging Face all-MiniLM-L6-v2 model (runs locally!)
    - Embeds: name + schema_name + description
    - Pads 384-dim embeddings to 1536 (pgvector column size)
    - Skips rows where embedding already exists
    - Records failures in embedding_failures table
    - Respects workspace_id isolation

Cost: $0.00 - Completely FREE! 🎉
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
from sentence_transformers import SentenceTransformer

EMBEDDING_MODEL = "all-MiniLM-L6-v2"
EMBEDDING_DIM = 1536  # Pad 384 to 1536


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


def load_model():
    """Load FREE Hugging Face embedding model"""
    print(f"📦 Loading FREE model: {EMBEDDING_MODEL} (runs locally!)")
    model = SentenceTransformer(EMBEDDING_MODEL)
    print("✅ Model loaded successfully!")
    return model


def get_embedding(model, text: str):
    """Generate FREE embedding (pads 384 dims to 1536)"""
    embedding_384 = model.encode(text).tolist()
    # Pad to 1536 dimensions
    embedding_1536 = embedding_384 + [0.0] * (EMBEDDING_DIM - len(embedding_384))
    return embedding_1536


def prepare_text(dataset):
    """Prepare text for embedding from dataset fields"""
    parts = []
    
    if dataset['name']:
        parts.append(f"Dataset: {dataset['name']}")
    
    if dataset['schema_name']:
        parts.append(f"Schema: {dataset['schema_name']}")
    
    if dataset['description']:
        parts.append(f"Description: {dataset['description']}")
    
    return " | ".join(parts) if parts else "Dataset"


def main():
    parser = argparse.ArgumentParser(description="Backfill FREE dataset embeddings using Hugging Face")
    parser.add_argument("--dry-run", action="store_true", help="Preview without making changes")
    parser.add_argument("--limit", type=int, help="Limit number of datasets to process")
    args = parser.parse_args()
    
    print("=" * 60)
    print("🆓 FREE EMBEDDING BACKFILL (Hugging Face)")
    print("=" * 60)
    
    conn = get_connection()
    check_prerequisites(conn)
    
    # Count datasets
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT COUNT(*) as total FROM dataset WHERE embedding IS NULL")
        count = cur.fetchone()['total']
        print(f"📊 Datasets needing embeddings: {count}")
    
    if count == 0:
        print("✅ All datasets already have embeddings!")
        return
    
    if args.dry_run:
        print("\n⚠️  DRY RUN MODE - no changes will be made")
    
    # Load model
    model = load_model()
    
    # Get datasets
    limit_clause = f"LIMIT {args.limit}" if args.limit else ""
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"""
            SELECT id, name, schema_name, description, workspace_id
            FROM dataset
            WHERE embedding IS NULL
            ORDER BY id
            {limit_clause}
        """)
        datasets = cur.fetchall()
    
    print(f"\n🚀 Processing {len(datasets)} datasets...")
    print(f"💰 Cost: $0.00 (Completely FREE!)")
    print()
    
    success_count = 0
    fail_count = 0
    
    for idx, dataset in enumerate(datasets, 1):
        try:
            # Prepare text
            text = prepare_text(dataset)
            
            # Generate embedding
            if not args.dry_run:
                embedding = get_embedding(model, text)
                
                # Update database
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE dataset SET embedding = %s WHERE id = %s",
                        (embedding, dataset['id'])
                    )
                conn.commit()
            
            success_count += 1
            print(f"✅ [{idx}/{len(datasets)}] {dataset['name'][:50]}")
        
        except Exception as e:
            fail_count += 1
            print(f"❌ [{idx}/{len(datasets)}] {dataset['name'][:50]} - ERROR: {e}")
            
            if not args.dry_run:
                # Log failure
                try:
                    with conn.cursor() as cur:
                        cur.execute("""
                            INSERT INTO embedding_failures (dataset_id, error_message, failed_at)
                            VALUES (%s, %s, NOW())
                        """, (dataset['id'], str(e)))
                    conn.commit()
                except:
                    pass
    
    conn.close()
    
    print()
    print("=" * 60)
    print("📊 SUMMARY")
    print("=" * 60)
    print(f"✅ Success: {success_count}")
    print(f"❌ Failed:  {fail_count}")
    print(f"💰 Total cost: $0.00 (FREE!)")
    print()
    
    if args.dry_run:
        print("⚠️  This was a dry run. Run without --dry-run to apply changes.")


if __name__ == "__main__":
    main()
