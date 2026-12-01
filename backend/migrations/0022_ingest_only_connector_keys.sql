-- Permit narrowly scoped desktop connector keys without widening read-only keys.
ALTER TABLE public.workspace_api_key
    DROP CONSTRAINT IF EXISTS workspace_api_key_scopes_check;

ALTER TABLE public.workspace_api_key
    ADD CONSTRAINT workspace_api_key_scopes_check
    CHECK (scopes <@ ARRAY['read', 'ingest']::TEXT[]);

COMMENT ON TABLE public.workspace_api_key IS
    'Workspace-scoped API keys. Read keys access catalog reads; ingest keys can only preview and commit selected file metadata.';
