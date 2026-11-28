"""Per-asset catalog entitlements (migration 0020).

A stewardship approval creates an ``ACTIVE`` grant row. That grant lets the
named member use the reviewed read-only query runner for that one asset even
though they do not hold the workspace-wide ``data:preview`` role.

This is a Kairos entitlement. It never changes the source warehouse's own
permissions.
"""
from __future__ import annotations

SOURCE_PREVIEW = "SOURCE_PREVIEW"


def has_source_preview_grant(cur, workspace_id: str, user_id: str, dataset_id: str) -> bool:
    """True when an active SOURCE_PREVIEW grant exists for this member+asset."""
    cur.execute(
        """
        SELECT 1
          FROM stewardship_grant
         WHERE workspace_id = %s::uuid
           AND dataset_id = %s::uuid
           AND user_id = %s::uuid
           AND scope = 'SOURCE_PREVIEW'
           AND status = 'ACTIVE'
         LIMIT 1
        """,
        (str(workspace_id), str(dataset_id), str(user_id)),
    )
    return cur.fetchone() is not None
