-- Persist source-declared metadata (for example dbt meta.owner/domain) without
-- treating a team/role declaration as a verified Kairos user assignment.
ALTER TABLE dataset
    ADD COLUMN IF NOT EXISTS source_metadata JSONB NOT NULL DEFAULT '{}'::jsonb;

COMMENT ON COLUMN dataset.source_metadata IS
    'Safe source-declared metadata from import adapters; distinct from assigned owner_name/owner_id.';

-- The normalized upload envelope is retained in raw_event. Backfill prior
-- imports by exact namespace + schema + asset name identity so users do not
-- need to upload the same manifest again after applying this migration.
UPDATE dataset AS d
SET source_metadata = d.source_metadata || imported.metadata,
    description = COALESCE(d.description, NULLIF(imported.metadata->>'description', '')),
    tags = CASE
        WHEN cardinality(COALESCE(d.tags, ARRAY[]::TEXT[])) = 0
             AND jsonb_typeof(imported.metadata->'tags') = 'array'
        THEN ARRAY(SELECT jsonb_array_elements_text(imported.metadata->'tags'))
        ELSE d.tags
    END
FROM (
    SELECT DISTINCT ON (a->>'namespace', a->>'name', a->'metadata'->>'schema')
           a->>'namespace' AS namespace,
           a->>'name' AS name,
           a->'metadata'->>'schema' AS schema_name,
           a->'metadata' AS metadata
    FROM raw_event AS r
    CROSS JOIN LATERAL jsonb_array_elements(r.payload->'assets') AS a
    WHERE r.source_system IN ('upload', 'github')
      AND jsonb_typeof(r.payload->'assets') = 'array'
      AND jsonb_typeof(a->'metadata') = 'object'
    ORDER BY a->>'namespace', a->>'name', a->'metadata'->>'schema'
) AS imported
WHERE d.namespace = imported.namespace
  AND d.name = imported.name
  AND d.schema_name = COALESCE(imported.schema_name, d.schema_name);
