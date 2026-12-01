"""
backend/app/services/embedding_service.py
──────────────────────────────────────────
Automatic dataset embedding service for semantic search.

Auto re-embeds datasets when name or description changes via metadata API.
Maintains embedding freshness + diagnostic tracking.

Design decisions:
- Never silently fail: failed embeds keep old vector + record diagnostic
- Uses same OpenAI model (text-embedding-3-small, 1536 dim) as backfill script
- Workspace isolation: all embeds scoped to dataset's workspace
"""
from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Optional

from openai import OpenAI

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIM = 1536


def prepare_dataset_text(dataset: dict) -> str:
    """
    Prepare dataset text for embedding generation.
    
    Combines name, schema, description into a single text representation.
    
    Parameters:
        dataset: Dataset dictionary with keys: name, schema_name, description
    
    Returns:
        Combined text string for embedding
    """
    parts = []
    
    if dataset.get("name"):
        parts.append(f"Dataset: {dataset['name']}")
    
    if dataset.get("schema_name"):
        parts.append(f"Schema: {dataset['schema_name']}")
    
    if dataset.get("description"):
        parts.append(f"Description: {dataset['description']}")
    
    return " | ".join(parts) if parts else ""


def generate_embedding(text: str) -> Optional[list[float]]:
    """
    Generate OpenAI embedding for text.
    
    Parameters:
        text: Text to embed
    
    Returns:
        Embedding vector (1536 dimensions) or None if generation fails
    """
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    
    if not api_key:
        logger.warning("OPENAI_API_KEY not configured - cannot generate embedding")
        return None
    
    if not text.strip():
        logger.warning("Empty text provided for embedding generation")
        return None
    
    try:
        client = OpenAI(api_key=api_key)
        response = client.embeddings.create(
            model=EMBEDDING_MODEL,
            input=text,
            encoding_format="float"
        )
        
        embedding = response.data[0].embedding
        
        # Validate dimension
        if len(embedding) != EMBEDDING_DIM:
            logger.error(f"Unexpected embedding dimension: {len(embedding)} (expected {EMBEDDING_DIM})")
            return None
        
        return embedding
    
    except Exception as e:
        logger.error(f"Failed to generate embedding: {e}")
        return None


def update_dataset_embedding(cur, dataset_id: str, embedding: Optional[list[float]]) -> None:
    """
    Update dataset embedding in database.
    
    Parameters:
        cur: Database cursor
        dataset_id: Dataset UUID
        embedding: Embedding vector (or None to clear)
    """
    cur.execute(
        """
        UPDATE dataset 
        SET embedding = %s, 
            embedding_updated_at = NOW()
        WHERE id = %s
        """,
        (embedding, dataset_id)
    )
    
    logger.info(f"Updated embedding for dataset {dataset_id}")


def record_embedding_diagnostic(
    cur, 
    dataset_id: str,
    workspace_id: str,
    error: str,
    metadata: Optional[dict] = None
) -> None:
    """
    Record embedding generation failure for monitoring.
    
    Creates audit trail when embedding fails so staleness is never silent.
    
    Parameters:
        cur: Database cursor
        dataset_id: Dataset UUID
        workspace_id: Workspace UUID (for multi-tenant isolation)
        error: Error message
        metadata: Optional additional context (e.g., text length, model version)
    """
    cur.execute(
        """
        INSERT INTO embedding_diagnostics 
        (dataset_id, workspace_id, error_message, metadata, recorded_at)
        VALUES (%s, %s, %s, %s, NOW())
        """,
        (dataset_id, workspace_id, error, metadata)
    )
    
    logger.warning(f"Recorded embedding diagnostic for {dataset_id}: {error}")


def auto_reembed_dataset(cur, dataset_id: str) -> bool:
    """
    Automatically re-embed a dataset after metadata changes.
    
    Called by metadata update routes when name/description changes.
    
    Parameters:
        cur: Database cursor (must be in active transaction)
        dataset_id: Dataset UUID to re-embed
    
    Returns:
        True if embedding succeeded, False otherwise (old embedding kept)
    """
    # Fetch current dataset metadata
    cur.execute(
        """
        SELECT id, name, schema_name, description, embedding, workspace_id
        FROM dataset
        WHERE id = %s
        """,
        (dataset_id,)
    )
    
    result = cur.fetchone()
    
    if not result:
        logger.error(f"Dataset {dataset_id} not found for re-embedding")
        return False
    
    dataset = dict(result) if hasattr(result, 'keys') else {
        "id": result[0],
        "name": result[1],
        "schema_name": result[2],
        "description": result[3],
        "embedding": result[4],
        "workspace_id": result[5]
    }
    
    # Prepare text
    text = prepare_dataset_text(dataset)
    
    if not text.strip():
        logger.warning(f"Empty text for dataset {dataset_id} - skipping embedding")
        # Clear embedding if no meaningful text
        update_dataset_embedding(cur, dataset_id, None)
        return True
    
    # Generate new embedding
    embedding = generate_embedding(text)
    
    if embedding is None:
        # Keep old embedding, record diagnostic
        error_msg = "Failed to generate embedding (kept old vector)"
        record_embedding_diagnostic(
            cur, 
            dataset_id,
            dataset["workspace_id"],
            error_msg,
            metadata={"text_length": len(text), "model": EMBEDDING_MODEL}
        )
        logger.warning(f"Kept old embedding for {dataset_id} due to generation failure")
        return False
    
    # Update with new embedding
    update_dataset_embedding(cur, dataset_id, embedding)
    
    return True
