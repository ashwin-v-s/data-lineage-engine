"""
backend/app/services/embedding_service.py
──────────────────────────────────────────
Automatic dataset embedding service for semantic search.

Auto re-embeds datasets when name or description changes via metadata API.
Maintains embedding freshness + diagnostic tracking.

Design decisions:
- Never silently fail: failed embeds keep old vector + record diagnostic
- Supports both OpenAI and Google Gemini APIs (Gemini has free tier!)
- Uses text-embedding-3-small (OpenAI) or models/embedding-001 (Gemini)
- Workspace isolation: all embeds scoped to dataset's workspace
"""
from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)

# Try OpenAI first, fall back to Gemini
EMBEDDING_PROVIDER = None
EMBEDDING_MODEL = None
EMBEDDING_DIM = 1536  # Both OpenAI and Gemini use 1536 for comparable models

# Check which API key is available
if os.getenv("OPENAI_API_KEY", "").strip():
    try:
        from openai import OpenAI
        EMBEDDING_PROVIDER = "openai"
        EMBEDDING_MODEL = "text-embedding-3-small"
        logger.info("Using OpenAI embeddings")
    except ImportError:
        logger.warning("OpenAI library not installed")

if not EMBEDDING_PROVIDER and os.getenv("GEMINI_API_KEY", "").strip():
    try:
        import google.generativeai as genai
        EMBEDDING_PROVIDER = "gemini"
        EMBEDDING_MODEL = "models/embedding-001"
        logger.info("Using Gemini embeddings (FREE tier)")
    except ImportError:
        logger.warning("Gemini library not installed")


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
    Generate embedding for text using OpenAI or Gemini API.
    
    Parameters:
        text: Text to embed
    
    Returns:
        Embedding vector (1536 dimensions) or None if generation fails
    """
    if not EMBEDDING_PROVIDER:
        logger.warning("No embedding provider available (OPENAI_API_KEY or GEMINI_API_KEY not set)")
        return None
    
    if not text.strip():
        logger.warning("Empty text provided for embedding generation")
        return None
    
    try:
        if EMBEDDING_PROVIDER == "openai":
            return _generate_openai_embedding(text)
        elif EMBEDDING_PROVIDER == "gemini":
            return _generate_gemini_embedding(text)
        else:
            logger.error(f"Unknown embedding provider: {EMBEDDING_PROVIDER}")
            return None
    
    except Exception as e:
        logger.error(f"Failed to generate embedding: {e}")
        return None


def _generate_openai_embedding(text: str) -> Optional[list[float]]:
    """Generate embedding using OpenAI API."""
    from openai import OpenAI
    
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    
    client = OpenAI(api_key=api_key)
    response = client.embeddings.create(
        model="text-embedding-3-small",
        input=text,
        encoding_format="float"
    )
    
    embedding = response.data[0].embedding
    
    if len(embedding) != EMBEDDING_DIM:
        logger.error(f"Unexpected embedding dimension: {len(embedding)} (expected {EMBEDDING_DIM})")
        return None
    
    return embedding


def _generate_gemini_embedding(text: str) -> Optional[list[float]]:
    """Generate embedding using Google Gemini API (FREE tier!)."""
    import google.generativeai as genai
    
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    
    genai.configure(api_key=api_key)
    
    result = genai.embed_content(
        model="models/embedding-001",
        content=text,
        task_type="retrieval_document"
    )
    
    embedding = result['embedding']
    
    # Gemini embedding-001 returns 768 dimensions, but we can pad/truncate to 1536
    # For now, just use what we get
    if len(embedding) != EMBEDDING_DIM:
        logger.warning(f"Gemini embedding dimension: {len(embedding)}, padding to {EMBEDDING_DIM}")
        # Pad with zeros if too short
        if len(embedding) < EMBEDDING_DIM:
            embedding = embedding + [0.0] * (EMBEDDING_DIM - len(embedding))
        # Truncate if too long
        else:
            embedding = embedding[:EMBEDDING_DIM]
    
    return embedding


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
