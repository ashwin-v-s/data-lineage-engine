"""Catalog entitlements created by stewardship approval (migration 0020)."""
from __future__ import annotations

import uuid
from contextlib import contextmanager

import pytest
from fastapi import HTTPException

from backend.app.api.routes import quality, stewardship
from backend.app.services.asset_access import has_source_preview_grant

DATASET = "77777777-7777-4777-8777-777777777777"
REQUESTER = "11111111-1111-4111-8111-111111111111"
APPROVER = "44444444-4444-4444-8444-444444444444"


class _ResultCursor:
    def __init__(self, calls, relation="public.stewardship_grant", grant_row=None):
        self.calls = calls
        self.relation = relation
        self.grant_row = grant_row
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def execute(self, query, params=()):
        sql = " ".join(query.split())
        self.calls.append((sql, params))
        if sql.startswith("SELECT to_regclass"):
            self.rows = [{"relation": self.relation}]
        elif sql.startswith("SELECT status, kind"):
            self.rows = [{
                "status": "PENDING", "kind": "access",
                "dataset_id": DATASET, "requested_by": REQUESTER,
            }]
        elif sql.startswith("UPDATE stewardship_request"):
            self.rows = [{
                "id": "99999999-9999-4999-8999-999999999999", "kind": "access",
                "dataset_id": DATASET, "asset_label": "sales.orders", "title": None,
                "detail": "need it", "requested_by": REQUESTER, "requested_by_label": None,
                "status": "APPROVED", "resolution_note": "ok", "resolved_by": APPROVER,
                "resolved_at": None, "created_at": None, "updated_at": None,
            }]
        elif sql.startswith("INSERT INTO stewardship_grant"):
            self.rows = [{
                "id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
                "request_id": "99999999-9999-4999-8999-999999999999",
                "dataset_id": DATASET, "user_id": REQUESTER,
                "scope": "SOURCE_PREVIEW", "status": "ACTIVE",
                "granted_by": APPROVER, "granted_at": None,
                "revoked_by": None, "revoked_at": None, "note": "ok",
            }]
        elif sql.startswith("INSERT INTO audit_event"):
            self.rows = []
        elif "FROM stewardship_grant" in sql:
            self.rows = [self.grant_row] if self.grant_row else []
        else:
            raise AssertionError(f"Unexpected SQL: {sql}")

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class _Connection:
    def __init__(self, cursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def cursor(self, *_args, **_kwargs):
        return self._cursor


def _wire(monkeypatch, module, cursor):
    @contextmanager
    def conn():
        yield _Connection(cursor)

    monkeypatch.setattr(module, "get_conn", conn)


def test_approval_creates_an_active_source_preview_grant(monkeypatch):
    calls = []
    _wire(monkeypatch, stewardship, _ResultCursor(calls))

    result = stewardship._resolve(uuid.UUID(REQUESTER), "APPROVED", "ok", {"id": APPROVER})

    assert result["grant"]["status"] == "ACTIVE"
    assert result["grant"]["scope"] == "SOURCE_PREVIEW"
    insert = [params for sql, params in calls if sql.startswith("INSERT INTO stewardship_grant")]
    assert insert and str(insert[0][1]) == DATASET and str(insert[0][2]) == REQUESTER


def test_rejection_creates_no_grant(monkeypatch):
    calls = []
    _wire(monkeypatch, stewardship, _ResultCursor(calls))

    result = stewardship._resolve(uuid.UUID(REQUESTER), "REJECTED", "no", {"id": APPROVER})

    assert result["grant"] is None
    assert not any(sql.startswith("INSERT INTO stewardship_grant") for sql, _ in calls)


def test_grant_lookup_returns_true_for_an_active_row():
    class _Cur:
        def execute(self, query, params=()):
            self.query = " ".join(query.split())

        def fetchone(self):
            return (1,)

    assert has_source_preview_grant(_Cur(), "w", REQUESTER, DATASET) is True


class _GrantCursor:
    def __init__(self, granted):
        self.granted = granted

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def execute(self, query, params=()):
        self.query = " ".join(query.split())

    def fetchone(self):
        if self.query.startswith("SELECT to_regclass"):
            return ("public.stewardship_grant",)
        return (1,) if self.granted else None


def test_editor_without_a_grant_is_denied(monkeypatch):
    monkeypatch.setattr(quality, "user_role", lambda _user: "editor")
    monkeypatch.setattr(quality.db_module, "_workspace_id", type("W", (), {"get": lambda self: "w"})())
    _wire(monkeypatch, quality, _GrantCursor(False))

    with pytest.raises(HTTPException) as exc:
        quality._ensure_source_preview({"id": REQUESTER}, DATASET)
    assert exc.value.status_code == 403
    assert "stewardship grant" in exc.value.detail


def test_editor_with_a_grant_is_allowed(monkeypatch):
    monkeypatch.setattr(quality, "user_role", lambda _user: "editor")
    monkeypatch.setattr(quality.db_module, "_workspace_id", type("W", (), {"get": lambda self: "w"})())
    _wire(monkeypatch, quality, _GrantCursor(True))

    quality._ensure_source_preview({"id": REQUESTER}, DATASET)
