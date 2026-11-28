"""`data:preview` is a named permission, not an edit role.

Editors can manage metadata assertions; only owner/admin may read source rows.
The membership lookup is exercised for real against a small connection double.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from backend.app import db as db_module
from backend.app.api.routes import membership


class _Cursor:
    def __init__(self, role):
        self.role = role
        self.query = ""

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def execute(self, query, params=()):
        self.query = " ".join(query.split())

    def fetchone(self):
        if self.query.startswith("SELECT to_regclass"):
            return ("public.workspace_member",)
        if self.query.startswith("SELECT role FROM workspace_member"):
            return (self.role,) if self.role else None
        raise AssertionError(f"Unexpected SQL: {self.query}")


class _Connection:
    def __init__(self, role):
        self.role = role

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def cursor(self, *_args, **_kwargs):
        return _Cursor(self.role)


class _Workspace:
    def __init__(self, workspace_id):
        self.workspace_id = workspace_id

    def get(self):
        return self.workspace_id


def _wire(monkeypatch, role):
    monkeypatch.setattr(membership, "get_conn", lambda: _Connection(role))
    monkeypatch.setattr(db_module, "_workspace_id", _Workspace("workspace-1"))


@pytest.mark.parametrize("role", ["owner", "admin"])
def test_owner_and_admin_hold_data_preview(monkeypatch, role):
    _wire(monkeypatch, role)
    membership.ensure_permission({"id": "user-1"}, "data:preview")


@pytest.mark.parametrize("role", ["editor", "viewer", None])
def test_edit_and_read_roles_do_not_hold_data_preview(monkeypatch, role):
    _wire(monkeypatch, role)
    with pytest.raises(HTTPException) as exc:
        membership.ensure_permission({"id": "user-1"}, "data:preview")
    assert exc.value.status_code == 403
    assert "data:preview" in exc.value.detail
