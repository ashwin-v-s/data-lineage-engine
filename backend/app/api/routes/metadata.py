"""
Metadata Editing API Routes
Handles inline editing of descriptions, tags, and custom properties
"""

import logging
import re
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from backend.app.api.routes.membership import require_role
from backend.app.auth import require_user
from backend.app.db import get_db_connection
from backend.app.schemas.metadata import (
    BulkMetadataUpdate,
    BulkUpdateResponse,
    EditableField,
    EntityMetadata,
    MetadataUpdateResponse,
)
from backend.app.services.asset_versions import ensure_baseline_version, record_asset_version
from backend.app.services.embedding_service import auto_reembed_dataset

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/metadata", tags=["metadata"], dependencies=[Depends(require_user)])

# Editing catalog metadata is a write: viewers are read-only and must receive
# 403 (docs/DEMO_1_SIGNIN_WORKSPACE_ISOLATION.md, RBAC lifecycle).
metadata_write_role = require_role("owner", "admin", "editor")

_UUID_RE = re.compile(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$',
    re.IGNORECASE,
)


def _uuid_or_404(asset_id: str) -> str:
    """Reject a malformed asset id as not-found instead of failing in SQL.

    Passing a non-UUID string to ``id = %s`` makes PostgreSQL raise 22P02,
    which used to surface as an HTTP 500 for a resource that simply does not
    exist here.
    """
    if not asset_id or not _UUID_RE.match(asset_id):
        raise HTTPException(status_code=404, detail="Dataset not found")
    return asset_id


# ═══════════════════════════════════════════════════════════════════
# Single Field Updates
# ═══════════════════════════════════════════════════════════════════

@router.put("/{asset_id}/description", dependencies=[Depends(metadata_write_role)])
def update_description(
    asset_id: str,
    description: str = "",
    user: dict = Depends(require_user),
) -> MetadataUpdateResponse:
    """
    Update asset description (inline editing)
    
    Parameters:
        asset_id: Dataset ID
        description: New description (empty string to clear)
        user: User resolved from the verified Supabase access token
    
    Returns:
        Confirmation of update
    """
    current_user = user.get("email") or user["id"]
    asset_id = _uuid_or_404(asset_id)
    if description is not None and len(description) > 500:
        raise HTTPException(status_code=400, detail="Description must be 500 characters or less")
    conn = get_db_connection()
    try:
        cur = conn.cursor(row_factory=dict)
        
        # Get current description
        cur.execute(
            "SELECT description FROM dataset WHERE id = %s",
            (asset_id,)
        )
        result = cur.fetchone()
        
        if not result:
            raise HTTPException(status_code=404, detail="Dataset not found")
        
        old_value = result.get("description")
        ensure_baseline_version(cur, asset_id, current_user)
        
        # Validate description length
        if len(description) > 500:
            raise HTTPException(
                status_code=400,
                detail="Description must be 500 characters or less"
            )
        
        # Update description
        cur.execute(
            """
            UPDATE dataset 
            SET description = %s, last_modified_by = %s, last_modified_at = NOW()
            WHERE id = %s
            """,
            (description if description else None, current_user, asset_id)
        )
        
        # Audit log
        cur.execute(
            """
            INSERT INTO audit_log (asset_id, field_name, old_value, new_value, changed_by, change_type)
            VALUES (%s, 'description', %s, %s, %s, 'UPDATE')
            """,
            (asset_id, old_value, description, current_user)
        )
        record_asset_version(cur, asset_id, current_user, "Description updated")
        
        # Auto re-embed for semantic search freshness
        auto_reembed_dataset(cur, asset_id)
        
        conn.commit()
        
        logger.info(f"Updated description for {asset_id}")
        
        return MetadataUpdateResponse(
            asset_id=UUID(asset_id),
            field_updated="description",
            old_value=old_value,
            new_value=description,
            updated_at=datetime.utcnow(),
            updated_by=current_user
        )
    
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        logger.error(f"Error updating description: {e}")
        raise HTTPException(status_code=500, detail="Failed to update description")
    
    finally:
        cur.close()
        conn.close()


@router.put("/{asset_id}/tags", dependencies=[Depends(metadata_write_role)])
def update_tags(
    asset_id: str,
    add_tags: Optional[list[str]] = None,
    remove_tags: Optional[list[str]] = None,
    set_tags: Optional[list[str]] = None,
    user: dict = Depends(require_user),
):
    """
    Update asset tags (add, remove, or replace)
    
    Parameters:
        asset_id: Dataset ID
        add_tags: Tags to add
        remove_tags: Tags to remove
        set_tags: Replace all tags (if provided, add_tags and remove_tags are ignored)
        current_user: User making the update
    
    Returns:
        Updated tags
    """
    current_user = user.get("email") or user["id"]
    asset_id = _uuid_or_404(asset_id)
    for tag in (add_tags or []) + (remove_tags or []) + (set_tags or []):
        if not tag.strip() or len(tag.strip()) > 50:
            raise HTTPException(status_code=422, detail="Tags must contain 1–50 non-whitespace characters.")
    conn = get_db_connection()
    try:
        cur = conn.cursor(row_factory=dict)
        
        # Get current tags (simplified - stored as JSON in real implementation)
        cur.execute("SELECT tags FROM dataset WHERE id = %s", (asset_id,))
        result = cur.fetchone()
        
        if not result:
            raise HTTPException(status_code=404, detail="Dataset not found")
        
        current_tags = result.get("tags") or []
        old_tags = current_tags.copy()
        ensure_baseline_version(cur, asset_id, current_user)
        
        # Calculate new tags
        if set_tags is not None:
            new_tags = set_tags
        else:
            new_tags = set(current_tags)
            if add_tags:
                new_tags.update(add_tags)
            if remove_tags:
                new_tags.difference_update(remove_tags)
            new_tags = list(new_tags)
        
        # Validate tag count
        if len(new_tags) > 20:
            raise HTTPException(status_code=400, detail="Maximum 20 tags allowed")
        
        # Update tags
        cur.execute(
            """
            UPDATE dataset 
            SET tags = %s, last_modified_by = %s, last_modified_at = NOW()
            WHERE id = %s
            """,
            (new_tags, current_user, asset_id)
        )
        
        # Audit log
        cur.execute(
            """
            INSERT INTO audit_log (asset_id, field_name, old_value, new_value, changed_by, change_type)
            VALUES (%s, 'tags', %s, %s, %s, 'UPDATE')
            """,
            (asset_id, str(old_tags), str(new_tags), current_user)
        )
        record_asset_version(cur, asset_id, current_user, "Tags updated")
        
        conn.commit()
        
        logger.info(f"Updated tags for {asset_id}")
        
        return {"asset_id": asset_id, "tags": new_tags, "updated_by": current_user}
    
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        logger.error(f"Error updating tags: {e}")
        raise HTTPException(status_code=500, detail="Failed to update tags")
    
    finally:
        cur.close()
        conn.close()


# ═══════════════════════════════════════════════════════════════════
# Bulk Updates
# ═══════════════════════════════════════════════════════════════════

@router.post("/bulk-update", dependencies=[Depends(metadata_write_role)])
def bulk_update_metadata(
    request: BulkMetadataUpdate,
    user: dict = Depends(require_user),
) -> BulkUpdateResponse:
    """
    Bulk update metadata for multiple assets
    
    Parameters:
        request: Bulk update request
        current_user: User making the update
    
    Returns:
        Summary of bulk update
    """
    current_user = user.get("email") or user["id"]
    if request.custom_properties is not None:
        raise HTTPException(status_code=501, detail="Bulk custom properties are not supported by the current catalog schema.")
    if request.description is None and not request.add_tags and not request.remove_tags:
        raise HTTPException(status_code=422, detail="Provide a description or tag change.")
    if len(request.asset_ids) > 100 or len(set(request.asset_ids)) != len(request.asset_ids):
        raise HTTPException(status_code=422, detail="Provide at most 100 unique asset IDs.")
    for tag in (request.add_tags or []) + (request.remove_tags or []):
        if not tag.strip() or len(tag.strip()) > 50:
            raise HTTPException(status_code=422, detail="Tags must contain 1–50 non-whitespace characters.")
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        
        if not request.asset_ids:
            raise HTTPException(status_code=422, detail="At least one asset ID is required.")
        cur.execute("SELECT id FROM dataset WHERE id = ANY(%s::uuid[])", ([str(asset_id) for asset_id in request.asset_ids],))
        found = {row[0] if not isinstance(row, dict) else row["id"] for row in cur.fetchall()}
        missing = [str(asset_id) for asset_id in request.asset_ids if str(asset_id) not in {str(value) for value in found}]
        if missing:
            raise HTTPException(status_code=404, detail="One or more assets were not found in the current workspace.")
        for asset_id in request.asset_ids:
            cur.execute("SELECT tags FROM dataset WHERE id=%s::uuid", (str(asset_id),))
            row = cur.fetchone()
            ensure_baseline_version(cur, str(asset_id), current_user)
            current_tags = row["tags"] if isinstance(row, dict) else row[0]
            tags = list(current_tags or [])
            if request.add_tags:
                tags.extend(tag.strip() for tag in request.add_tags if tag.strip() not in tags)
            if request.remove_tags:
                removals = {tag.strip() for tag in request.remove_tags}
                tags = [tag for tag in tags if tag not in removals]
            if len(tags) > 20:
                raise HTTPException(status_code=422, detail="An asset would exceed the 20-tag limit.")
            cur.execute("UPDATE dataset SET description=COALESCE(%s,description),tags=%s,last_modified_by=%s,last_modified_at=now() WHERE id=%s::uuid", (request.description,tags,current_user,str(asset_id)))
            if request.description is not None:
                cur.execute("INSERT INTO audit_log(asset_id,field_name,new_value,changed_by,change_type) VALUES (%s::uuid,'description',%s,%s,'UPDATE')", (str(asset_id),request.description,current_user))
            if request.add_tags or request.remove_tags:
                cur.execute("INSERT INTO audit_log(asset_id,field_name,new_value,changed_by,change_type) VALUES (%s::uuid,'tags',%s,%s,'UPDATE')", (str(asset_id),", ".join(tags),current_user))
            record_asset_version(cur, str(asset_id), current_user, "Bulk metadata update")
        conn.commit()
        updated_assets = list(request.asset_ids)
        return BulkUpdateResponse(
            total_updated=len(request.asset_ids),
            successful=len(updated_assets),
            failed=0,
            updated_assets=updated_assets,
            errors=None
        )
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        logger.error(f"Error in bulk update: {e}")
        raise HTTPException(status_code=500, detail="Bulk update failed")
    
    finally:
        cur.close()
        conn.close()


# ═══════════════════════════════════════════════════════════════════
# Editable Metadata View
# ═══════════════════════════════════════════════════════════════════

@router.get("/{asset_id}/editable", response_model=EntityMetadata)
def get_editable_metadata(asset_id: str):
    """
    Get metadata formatted for inline editing
    
    Parameters:
        asset_id: Dataset ID
    
    Returns:
        Entity metadata with editable fields
    """
    asset_id = _uuid_or_404(asset_id)
    conn = get_db_connection()
    try:
        cur = conn.cursor(row_factory=dict)
        
        cur.execute(
            """
            SELECT id, name, description, tags, owner_name as owner, 
                   steward_name as steward, created_at, last_modified_at, last_modified_by
            FROM dataset
            WHERE id = %s
            """,
            (asset_id,)
        )
        
        result = cur.fetchone()
        cur.close()
        conn.close()
        
        if not result:
            raise HTTPException(status_code=404, detail="Dataset not found")
        
        # Define editable fields
        editable_fields = [
            EditableField(
                name="description",
                label="Description",
                value=result.get("description"),
                type="textarea",
                placeholder="Enter dataset description...",
                max_length=500,
                required=False,
                editable=True
            ),
            EditableField(
                name="tags",
                label="Tags",
                value=",".join(result.get("tags") or []),
                type="tags",
                placeholder="Add tags (comma-separated)...",
                max_length=100,
                required=False,
                editable=True
            ),
        ]
        
        return EntityMetadata(
            id=result["id"],
            name=result["name"],
            description=result.get("description"),
            tags=result.get("tags") or [],
            owner=result.get("owner"),
            steward=result.get("steward"),
            created_at=result.get("created_at") or datetime.utcnow(),
            updated_at=result.get("last_modified_at") or result.get("created_at") or datetime.utcnow(),
            updated_by=result.get("last_modified_by"),
            editable_fields=editable_fields
        )
    
    except HTTPException:
        # A missing asset is a 404, not a server failure.
        raise
    except Exception as e:
        logger.error(f"Error fetching editable metadata: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch metadata")


# ═══════════════════════════════════════════════════════════════════
# Validation
# ═══════════════════════════════════════════════════════════════════

@router.post("/validate")
def validate_metadata_field(
    field: str,
    value: str
):
    """
    Validate metadata field before saving
    
    Parameters:
        field: Field name (e.g., 'description', 'tags')
        value: Field value to validate
    
    Returns:
        Validation result
    """
    errors = []
    
    if field == "description":
        if len(value) > 500:
            errors.append("Description must be 500 characters or less")
        if len(value.strip()) == 0:
            errors.append("Description cannot be empty")
    
    elif field == "tags":
        tags = [t.strip() for t in value.split(",") if t.strip()]
        if len(tags) > 20:
            errors.append("Maximum 20 tags allowed")
        for tag in tags:
            if len(tag) > 50:
                errors.append(f"Tag '{tag}' exceeds 50 character limit")
    
    return {
        "field": field,
        "valid": len(errors) == 0,
        "errors": errors
    }
