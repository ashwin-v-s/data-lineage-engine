-- Migration 0020: catalog-level stewardship grants.
-- Apply after 0019_trust_collaboration.sql.
--
-- An approved access request now creates an enforceable Kairos entitlement:
-- the named member may use the asset's source-preview surface (the reviewed
-- read-only runner) without holding the workspace-wide data:preview role.
--
-- This is a catalog entitlement only. It never changes permissions in the
-- source warehouse; a warehouse grant still requires the source's own admin.

CREATE TABLE public.stewardship_grant (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    workspace_id UUID NOT NULL
        DEFAULT NULLIF(current_setting('kairos.workspace_id', true), '')::uuid
        REFERENCES public.kairos_workspace(id) ON DELETE CASCADE,
    request_id UUID REFERENCES public.stewardship_request(id) ON DELETE SET NULL,
    dataset_id UUID NOT NULL REFERENCES public.dataset(id) ON DELETE CASCADE,
    user_id UUID NOT NULL,
    scope TEXT NOT NULL DEFAULT 'SOURCE_PREVIEW'
        CHECK (scope IN ('SOURCE_PREVIEW')),
    status TEXT NOT NULL DEFAULT 'ACTIVE'
        CHECK (status IN ('ACTIVE', 'REVOKED')),
    granted_by UUID NOT NULL,
    granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_by UUID,
    revoked_at TIMESTAMPTZ,
    note TEXT CHECK (note IS NULL OR length(note) <= 2000),
    CONSTRAINT stewardship_grant_revocation_pair CHECK (
        (status = 'ACTIVE' AND revoked_by IS NULL AND revoked_at IS NULL)
        OR (status = 'REVOKED' AND revoked_by IS NOT NULL AND revoked_at IS NOT NULL)
    )
);

-- One live grant per member, asset and scope; re-approval is idempotent.
CREATE UNIQUE INDEX stewardship_grant_active_key
    ON public.stewardship_grant (workspace_id, dataset_id, user_id, scope)
    WHERE status = 'ACTIVE';

CREATE INDEX idx_stewardship_grant_workspace_user
    ON public.stewardship_grant (workspace_id, user_id, status);

ALTER TABLE public.stewardship_grant ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.stewardship_grant FORCE ROW LEVEL SECURITY;
CREATE POLICY kairos_workspace_isolation ON public.stewardship_grant
    USING (workspace_id = NULLIF(current_setting('kairos.workspace_id', true), '')::uuid)
    WITH CHECK (workspace_id = NULLIF(current_setting('kairos.workspace_id', true), '')::uuid);

DO $$
DECLARE r TEXT;
BEGIN
    FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('REVOKE ALL ON TABLE public.%I FROM %I', 'stewardship_grant', r);
        END IF;
    END LOOP;
END $$;

REVOKE ALL ON TABLE public.stewardship_grant FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON TABLE public.stewardship_grant TO kairos_app;

COMMENT ON TABLE public.stewardship_grant IS
    'Approved catalog entitlement for one member and one asset. Grants source-preview use in Kairos only; never a warehouse permission.';
COMMENT ON COLUMN public.stewardship_grant.scope IS
    'SOURCE_PREVIEW: use the reviewed read-only query runner for this asset.';
