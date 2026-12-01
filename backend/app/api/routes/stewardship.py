"""Workspace stewardship requests (migration 0017).

A request is either ``access`` (a member asks for access to a catalog asset) or
``glossary`` (a member proposes a term).  Any authenticated member can raise
one; only an owner or admin can resolve it.  Approval of an ``access`` request
creates a catalog entitlement (migration 0020) — it never changes permissions
in the source warehouse, and it does not publish a glossary term.
"""
from __future__ import annotations

import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg2.extras import Json, RealDictCursor
from pydantic import BaseModel, Field, field_validator, model_validator

from backend.app.api.routes.membership import require_role, user_role
from backend.app.auth import require_user
from backend.app.db import get_conn

router = APIRouter(prefix="/stewardship", tags=["stewardship"], dependencies=[Depends(require_user)])

_UNPROVISIONED_DETAIL = "Stewardship requests are not provisioned (migration 0017 not applied)"

_REQUEST_COLUMNS = """
    id::text, kind, dataset_id::text, asset_label, title, detail,
    requested_by::text, requested_by_label, status, resolution_note,
    resolved_by::text, resolved_at, created_at, updated_at
"""

_GRANT_COLUMNS = """
    id::text, request_id::text, dataset_id::text, user_id::text, scope, status,
    granted_by::text, granted_at, revoked_by::text, revoked_at, note
"""

_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def _table_missing(cur, table: str) -> bool:
    cur.execute("SELECT to_regclass(%s) AS relation", (f"public.{table}",))
    row = cur.fetchone()
    if row is None:
        return True
    value = row["relation"] if hasattr(row, "keys") else row[0]
    return value is None


class RequestCreate(BaseModel):
    kind: Literal["access", "glossary"]
    detail: str = Field(min_length=1, max_length=4000)
    dataset_id: uuid.UUID | None = None
    asset_label: str | None = Field(default=None, max_length=1024)
    title: str | None = Field(default=None, max_length=160)

    @field_validator("detail")
    @classmethod
    def _detail_present(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("Describe the request before submitting it")
        return text

    @field_validator("asset_label", "title")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        return text or None

    @model_validator(mode="after")
    def _target_present(self):
        if self.kind == "access" and not self.asset_label:
            raise ValueError("An access request needs the asset it is for")
        if self.kind == "glossary" and not self.title:
            raise ValueError("A glossary proposal needs a term name")
        return self


class Resolution(BaseModel):
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("note")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        return text or None


def _serialise_grant(row) -> dict:
    data = dict(row)
    for key in ("granted_at", "revoked_at"):
        if data.get(key):
            data[key] = data[key].isoformat()
    return data


_REQUEST_KEYS = (
    "id", "kind", "dataset_id", "asset_label", "title", "detail",
    "requested_by", "requested_by_label", "status", "resolution_note",
    "resolved_by", "resolved_at", "created_at", "updated_at",
)


def _serialise(row) -> dict:
    data = dict(row) if hasattr(row, "keys") else dict(zip(_REQUEST_KEYS, row))
    for key in ("resolved_at", "created_at", "updated_at"):
        value = data.get(key)
        if value is not None and hasattr(value, "isoformat"):
            data[key] = value.isoformat()
    return {key: data.get(key) for key in _REQUEST_KEYS}


@router.get("/requests")
def list_requests(
    status: Literal["all", "pending", "approved", "rejected"] = Query(default="all"),
    kind: Literal["all", "access", "glossary"] = Query(default="all"),
    limit: int = Query(default=100, ge=1, le=200),
):
    conditions: list[str] = []
    params: list = []
    if status != "all":
        conditions.append("AND status = %s")
        params.append(status.upper())
    if kind != "all":
        conditions.append("AND kind = %s")
        params.append(kind)
    where = (" ".join(conditions)) if conditions else ""
    params.append(limit)
    with get_conn() as conn:
        with conn.cursor() as cur:
            if _table_missing(cur, "stewardship_request"):
                raise HTTPException(status_code=503, detail=_UNPROVISIONED_DETAIL)
            cur.execute(
                f"""
                SELECT {_REQUEST_COLUMNS}
                FROM stewardship_request
                WHERE workspace_id = current_setting('kairos.workspace_id', true)::uuid
                {where}
                ORDER BY (status = 'PENDING') DESC, created_at DESC
                LIMIT %s
                """,
                tuple(params),
            )
            rows = cur.fetchall()
    requests = [_serialise(r) for r in rows]
    counts = {"PENDING": 0, "APPROVED": 0, "REJECTED": 0}
    for item in requests:
        if item["status"] in counts:
            counts[item["status"]] += 1
    return {"ok": True, "requests": requests, "counts": counts, "count": len(requests)}


@router.post("/requests", status_code=201)
def create_request(body: RequestCreate, user: dict = Depends(require_user)):
    actor_id = user.get("id") or user.get("sub")
    if not actor_id or str(actor_id).startswith("api-key:"):
        # Machine credentials act for a workspace, not as a person who can raise
        # or be granted a stewardship request.
        raise HTTPException(status_code=403, detail="Stewardship requests require a signed-in member")
    with get_conn() as conn:
        with conn.cursor() as cur:
            if _table_missing(cur, "stewardship_request"):
                raise HTTPException(status_code=503, detail=_UNPROVISIONED_DETAIL)
            if body.dataset_id:
                # The asset must exist in the caller's workspace. RLS would hide
                # a foreign asset, but the foreign key alone would still accept
                # its id and leave a cross-tenant reference behind.
                cur.execute(
                    """
                    SELECT 1 FROM dataset
                     WHERE id = %s::uuid
                       AND workspace_id = current_setting('kairos.workspace_id', true)::uuid
                    """,
                    (str(body.dataset_id),),
                )
                if cur.fetchone() is None:
                    raise HTTPException(
                        status_code=422, detail="Catalog asset not found in this workspace"
                    )
            cur.execute(
                f"""
                INSERT INTO stewardship_request
                    (workspace_id, kind, dataset_id, asset_label, title, detail,
                     requested_by, requested_by_label)
                VALUES (
                    current_setting('kairos.workspace_id', true)::uuid,
                    %s, %s::uuid, %s, %s, %s, %s::uuid, %s
                )
                RETURNING {_REQUEST_COLUMNS}
                """,
                (
                    body.kind,
                    str(body.dataset_id) if body.dataset_id else None,
                    body.asset_label,
                    body.title,
                    body.detail,
                    str(actor_id),
                    user.get("email"),
                ),
            )
            row = cur.fetchone()
    return {"ok": True, "request": _serialise(row)}


def _resolve(request_id: uuid.UUID, status: Literal["APPROVED", "REJECTED"], note: str | None, user: dict) -> dict:
    grant = None
    grant_note: str | None = None
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if _table_missing(cur, "stewardship_request"):
                raise HTTPException(status_code=503, detail=_UNPROVISIONED_DETAIL)
            cur.execute(
                """
                SELECT status, kind, dataset_id::text AS dataset_id,
                       requested_by::text AS requested_by
                  FROM stewardship_request
                 WHERE id = %s::uuid
                   AND workspace_id = current_setting('kairos.workspace_id', true)::uuid
                """,
                (str(request_id),),
            )
            existing = cur.fetchone()
            if not existing:
                raise HTTPException(status_code=404, detail="Stewardship request not found")
            if existing["status"] != "PENDING":
                raise HTTPException(status_code=409, detail="This request has already been resolved")
            cur.execute(
                f"""
                UPDATE stewardship_request
                   SET status = %s, resolution_note = %s, resolved_by = %s::uuid,
                       resolved_at = now(), updated_at = now()
                 WHERE id = %s::uuid
                   AND workspace_id = current_setting('kairos.workspace_id', true)::uuid
                RETURNING {_REQUEST_COLUMNS}
                """,
                (status, note, str(user.get("id") or user.get("sub")), str(request_id)),
            )
            updated = cur.fetchone()

            # Approval of an access request creates the catalog entitlement.
            if (
                status == "APPROVED"
                and existing["kind"] == "access"
                and existing["dataset_id"]
                and _UUID.match(str(existing["requested_by"] or ""))
            ):
                if _table_missing(cur, "stewardship_grant"):
                    grant_note = (
                        "Approved, but grant storage is not provisioned "
                        "(migration 0020); the entitlement was not recorded."
                    )
                else:
                    cur.execute(
                        f"""
                        INSERT INTO stewardship_grant
                            (request_id, dataset_id, user_id, scope, granted_by, note)
                        VALUES (%s::uuid, %s::uuid, %s::uuid, 'SOURCE_PREVIEW', %s::uuid, %s)
                        ON CONFLICT (workspace_id, dataset_id, user_id, scope)
                            WHERE status = 'ACTIVE'
                        DO NOTHING
                        RETURNING {_GRANT_COLUMNS}
                        """,
                        (
                            str(request_id),
                            str(existing["dataset_id"]),
                            str(existing["requested_by"]),
                            str(user.get("id") or user.get("sub")),
                            note,
                        ),
                    )
                    inserted = cur.fetchone()
                    created = inserted is not None
                    if inserted is None:
                        cur.execute(
                            f"""
                            SELECT {_GRANT_COLUMNS} FROM stewardship_grant
                             WHERE workspace_id = current_setting('kairos.workspace_id', true)::uuid
                               AND dataset_id = %s::uuid AND user_id = %s::uuid
                               AND scope = 'SOURCE_PREVIEW' AND status = 'ACTIVE'
                             LIMIT 1
                            """,
                            (str(existing["dataset_id"]), str(existing["requested_by"])),
                        )
                        inserted = cur.fetchone()
                    if inserted:
                        grant = _serialise_grant(inserted)
                        if created:
                            cur.execute(
                                """
                                INSERT INTO audit_event
                                    (asset_id, event_type, severity, description, metadata, actor)
                                VALUES (%s::uuid, 'STEWARDSHIP_GRANT', 'INFO', %s, %s, %s)
                                """,
                                (
                                    str(existing["dataset_id"]),
                                    "Stewardship approval granted catalog source-preview access.",
                                    Json({"grant_id": grant["id"], "request_id": str(request_id), "scope": "SOURCE_PREVIEW"}),
                                    str(user.get("id") or user.get("sub")),
                                ),
                            )
    response = {"ok": True, "request": _serialise(updated), "grant": grant}
    if grant_note:
        response["grant_note"] = grant_note
    return response


@router.post("/requests/{request_id}/approve")
def approve_request(
    request_id: uuid.UUID,
    body: Resolution | None = None,
    user: dict = Depends(require_role("owner", "admin")),
):
    return _resolve(request_id, "APPROVED", body.note if body else None, user)


@router.post("/requests/{request_id}/reject")
def reject_request(
    request_id: uuid.UUID,
    body: Resolution | None = None,
    user: dict = Depends(require_role("owner", "admin")),
):
    return _resolve(request_id, "REJECTED", body.note if body else None, user)


@router.get("/grants")
def list_grants(user: dict = Depends(require_user)):
    """Active catalog entitlements: all for owner/admin, own for everyone else."""
    caller_id = str(user.get("id") or user.get("sub"))
    role = user_role(user)
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if _table_missing(cur, "stewardship_grant"):
                raise HTTPException(
                    status_code=503,
                    detail="Stewardship grants are not provisioned (migration 0020 not applied)",
                )
            params: list = []
            owner_filter = ""
            if role not in ("owner", "admin"):
                owner_filter = "AND user_id = %s::uuid"
                params.append(caller_id)
            cur.execute(
                f"""
                SELECT {_GRANT_COLUMNS} FROM stewardship_grant
                 WHERE workspace_id = current_setting('kairos.workspace_id', true)::uuid
                   AND status = 'ACTIVE' {owner_filter}
                 ORDER BY granted_at DESC
                """,
                tuple(params),
            )
            rows = [_serialise_grant(row) for row in cur.fetchall()]
    return {"grants": rows, "count": len(rows), "scope": "SOURCE_PREVIEW"}


@router.post("/grants/{grant_id}/revoke")
def revoke_grant(grant_id: uuid.UUID, user: dict = Depends(require_role("owner", "admin"))):
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if _table_missing(cur, "stewardship_grant"):
                raise HTTPException(
                    status_code=503,
                    detail="Stewardship grants are not provisioned (migration 0020 not applied)",
                )
            cur.execute(
                f"""
                UPDATE stewardship_grant
                   SET status = 'REVOKED', revoked_by = %s::uuid, revoked_at = now()
                 WHERE id = %s::uuid
                   AND workspace_id = current_setting('kairos.workspace_id', true)::uuid
                   AND status = 'ACTIVE'
                RETURNING {_GRANT_COLUMNS}
                """,
                (str(user.get("id") or user.get("sub")), str(grant_id)),
            )
            row = cur.fetchone()
            if row is not None:
                cur.execute(
                    """
                    INSERT INTO audit_event
                        (asset_id, event_type, severity, description, metadata, actor)
                    VALUES (%s::uuid, 'STEWARDSHIP_GRANT_REVOKED', 'INFO', %s, %s, %s)
                    """,
                    (
                        str(row["dataset_id"]),
                        "Stewardship catalog entitlement revoked.",
                        Json({"grant_id": str(grant_id), "scope": row["scope"]}),
                        str(user.get("id") or user.get("sub")),
                    ),
                )
    if row is None:
        raise HTTPException(status_code=404, detail="Active grant not found")
    return {"ok": True, "grant": _serialise_grant(row)}
