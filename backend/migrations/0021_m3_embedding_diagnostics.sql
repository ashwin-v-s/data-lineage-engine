-- ============================================================================
-- Migration 0021: M3 Embedding Diagnostics + Updated-At Tracking
-- ============================================================================
-- Purpose: Support auto re-embedding on metadata edits
-- - embedding_diagnostics table: tracks failed embed attempts (never silent)
-- - embedding_updated_at column: tracks last successful embed timestamp
--
-- Design decisions:
-- - Failed embeds keep old vector + record diagnostic (no staleness)
-- - Workspace-scoped diagnostics for multi-tenant isolation
-- - Indexed on dataset_id for fast lookup in monitoring UI
-- ============================================================================

-- Add embedding timestamp tracking to dataset table
ALTER TABLE dataset 
ADD COLUMN IF NOT EXISTS embedding_updated_at TIMESTAMPTZ;

COMMENT ON COLUMN dataset.embedding_updated_at IS 
'Last time embedding was successfully generated/updated. NULL = never embedded.';

-- Create embedding diagnostics table for failure tracking
CREATE TABLE IF NOT EXISTS embedding_diagnostics (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    dataset_id UUID NOT NULL REFERENCES dataset(id) ON DELETE CASCADE,
    workspace_id UUID NOT NULL,
    error_message TEXT NOT NULL,
    metadata JSONB,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    
    CONSTRAINT embedding_diagnostics_workspace_fk 
        FOREIGN KEY (workspace_id) REFERENCES kairos_workspace(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_embedding_diagnostics_dataset 
    ON embedding_diagnostics(dataset_id, recorded_at DESC);

CREATE INDEX IF NOT EXISTS idx_embedding_diagnostics_workspace 
    ON embedding_diagnostics(workspace_id, recorded_at DESC);

COMMENT ON TABLE embedding_diagnostics IS 
'Tracks embedding generation failures. Never silently stale: failed embed = old vector + diagnostic record.';

COMMENT ON COLUMN embedding_diagnostics.error_message IS 
'Human-readable error (e.g., "OpenAI API timeout", "empty text")';

COMMENT ON COLUMN embedding_diagnostics.metadata IS 
'Additional context: text_length, model version, retry count, etc.';

-- Enable RLS for multi-tenant isolation
ALTER TABLE embedding_diagnostics ENABLE ROW LEVEL SECURITY;

CREATE POLICY embedding_diagnostics_workspace_isolation ON embedding_diagnostics
    USING (workspace_id = current_setting('app.workspace_id', true)::uuid);

-- Backfill workspace_id for existing diagnostics (if any from manual testing)
UPDATE embedding_diagnostics ed
SET workspace_id = d.workspace_id
FROM dataset d
WHERE ed.dataset_id = d.id
  AND ed.workspace_id IS NULL;
