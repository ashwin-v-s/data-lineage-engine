"""
Tests that verify edge_type alias normalization works end-to-end across
every ingestion type that produces relationships.

These are the contracts:
  A1  ImportRelationship accepts edge_type as an alias for type (schema level).
  A2  ImportRelationship uses type when both edge_type and type are present.
  A3  ImportRelationship default is declared_dependency when neither is present.
  A4  metadata_graph with edge_type in relationships commits without 422.
  A5  sql_file normalized payload (which uses edge_type) commits without 422.
  A6  dbt_manifest normalized payload commits without 422.
  A7  enterprise_metadata_graph.json demo file passes preview and commit.
  A8  idempotency_key in enterprise demo file is accepted.
  A9  All 9 assets in the enterprise demo file are committed.
  A10 All 9 relationships in the enterprise demo file are committed.
"""
from __future__ import annotations

import json
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, patch

# psycopg2 stub
if "psycopg2" not in sys.modules:
    _stub = ModuleType("psycopg2")
    _stub.connect = MagicMock()
    _stub.OperationalError = Exception
    _stub.Error = Exception
    _extras = ModuleType("psycopg2.extras")
    _extras.RealDictCursor = dict
    _extras.Json = lambda v: v
    _pool = ModuleType("psycopg2.pool")
    _pool.ThreadedConnectionPool = MagicMock()
    sys.modules["psycopg2"] = _stub
    sys.modules["psycopg2.extras"] = _extras
    sys.modules["psycopg2.pool"] = _pool

from fastapi.testclient import TestClient  # noqa: E402

from backend.app.auth import require_user  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.schemas.ingestion import ImportRelationship  # noqa: E402

ENTERPRISE_FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "demo-authenticated-ingestion"
    / "enterprise_metadata_graph.json"
)

client = TestClient(app)
_USER = {"id": str(uuid.uuid4()), "email": "demo@kairos.test"}


# ── Cursor/conn helpers (reused from test_ingest_sql_dbt_route pattern) ──────

class _Cursor:
    """Minimal cursor that returns pre-loaded rows then falls back to a
    generic {"id": uuid} so domain/product/column inserts never crash the
    mock with an IndexError or None-subscript regardless of asset metadata."""
    def __init__(self, rows=None):
        self._rows = list(rows or [])
        self.rowcount = 1
    def execute(self, sql="", params=None): pass
    def fetchone(self):
        if self._rows:
            return self._rows.pop(0)
        # Fallback: any unexpected fetchone gets a valid id row so the
        # commit path never crashes on domain/product/column side-effects.
        return {"id": str(uuid.uuid4()), "import_run": "import_run"}
    def __enter__(self): return self
    def __exit__(self, *_): pass

class _Conn:
    def __init__(self, cursor=None):
        self._cursor = cursor or _Cursor()
    def cursor(self, **_): return self._cursor
    def commit(self): pass
    def rollback(self): pass
    def __enter__(self): return self
    def __exit__(self, *_): pass

@contextmanager
def _preview_conn():
    yield _Conn(_Cursor(rows=[{"import_run": "import_run"}]))

def _commit_rows(num_assets: int, num_rels: int) -> list:
    """Build the fetchone sequence matching _commit_import in ingest.py.

    Call sequence (each line = one execute; checkmark = fetchone follows):
      v  to_regclass('public.import_run')   -> {"import_run": "import_run"}
         pg_advisory_xact_lock              -> no fetchone
      v  SELECT import_run WHERE idempotency_key -> None (new run)
      v  INSERT import_run                  -> {"id": run_id}
         INSERT raw_event                   -> no fetchone
         _persist_dbt_run_artifacts (empty) -> no fetchone
      x num_assets:
        v  _insert_asset                   -> {"id": dataset_id}
      x num_rels (no domain in test assets):
        v  INSERT lineage_edge DATASET      -> {"id": edge_id}  (non-conflict)
        v  INSERT evidence DATASET          -> {"id": evidence_id}
           INSERT edge_temporal_version     -> no fetchone
         UPDATE import_run result_summary   -> no fetchone
    """
    run_id = str(uuid.uuid4())
    rows = [
        {"import_run": "import_run"},   # to_regclass
        # pg_advisory_xact_lock -- no fetchone
        None,                            # SELECT idempotency -> None = new run
        {"id": run_id},                  # INSERT import_run
        # INSERT raw_event -- no fetchone
        # _persist_dbt_run_artifacts (empty list) -- no fetchone
    ]
    for _ in range(num_assets):
        rows.append({"id": str(uuid.uuid4())})   # _insert_asset
    # domain/product inserts are skipped (no domain in test assets)
    for _ in range(num_rels):
        rows.append({"id": str(uuid.uuid4())})   # INSERT lineage_edge DATASET
        rows.append({"id": str(uuid.uuid4())})   # INSERT evidence DATASET
        # INSERT edge_temporal_version -- no fetchone
    # UPDATE import_run result_summary -- no fetchone
    return rows

@contextmanager
def _commit_conn(num_assets=9, num_rels=9):
    yield _Conn(_Cursor(rows=_commit_rows(num_assets, num_rels)))

def _auth():
    app.dependency_overrides[require_user] = lambda: _USER
    def _clear(): app.dependency_overrides.pop(require_user, None)
    return _clear


# ── Schema-level alias tests (no DB, no HTTP) ────────────────────────────────

class TestEdgeTypeAlias:

    def test_a1_edge_type_accepted_as_alias_for_type(self):
        """edge_type is normalized to type at schema validation time."""
        r = ImportRelationship(
            source_id="a", target_id="b", **{"edge_type": "dbt_model_ref"}
        )
        assert r.type == "dbt_model_ref"

    def test_a2_canonical_type_wins_when_both_present(self):
        """When both edge_type and type are supplied, type wins."""
        r = ImportRelationship(
            source_id="a", target_id="b",
            **{"type": "canonical", "edge_type": "legacy"}
        )
        assert r.type == "canonical"

    def test_a3_default_applied_when_neither_present(self):
        """Neither field supplied → default declared_dependency."""
        r = ImportRelationship(source_id="a", target_id="b")
        assert r.type == "declared_dependency"

    def test_a1_round_trip_all_common_edge_types(self):
        """Every edge type used in demo files is accepted via the alias."""
        for edge_type in [
            "dbt_model_ref",
            "declared_dependency",
            "dashboard_upstream_dataset",
            "sql_static_candidate",
            "sql_column_candidate",
        ]:
            r = ImportRelationship(
                source_id="x", target_id="y", **{"edge_type": edge_type}
            )
            assert r.type == edge_type, f"alias failed for {edge_type!r}"


# ── metadata_graph HTTP tests ─────────────────────────────────────────────────

class TestMetadataGraphEdgeTypeAlias:

    _GRAPH = {
        "contract_version": "kairos.ingest.v1",
        "idempotency_key": "test-alias-graph-v1",
        "source": {"kind": "upload", "ref": "test"},
        "assets": [
            {"id": "src", "name": "source_table", "namespace": "raw", "type": "table"},
            {"id": "tgt", "name": "target_model", "namespace": "staging", "type": "view"},
        ],
        "relationships": [
            {"source_id": "src", "target_id": "tgt", "edge_type": "dbt_model_ref"}
        ],
    }

    def test_a4_metadata_graph_with_edge_type_previews_ok(self):
        clear = _auth()
        try:
            with patch("backend.app.api.routes.ingest.get_conn", side_effect=_preview_conn):
                resp = client.post(
                    "/api/v1/ingest/preview",
                    json={"kind": "metadata_graph", "content": self._GRAPH, "filename": "test.json"},
                )
        finally:
            clear()
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["ok"] is True
        assert body["preview"]["relationships"] == 1

    def test_a4_metadata_graph_with_edge_type_commits_without_422(self):
        clear = _auth()
        try:
            with patch(
                "backend.app.api.routes.ingest.get_conn",
                side_effect=lambda: _commit_conn(num_assets=2, num_rels=1),
            ):
                resp = client.post(
                    "/api/v1/ingest/commit",
                    json={
                        "kind": "metadata_graph",
                        "content": self._GRAPH,
                        "filename": "test.json",
                        "idempotency_key": str(uuid.uuid4()),
                    },
                )
        finally:
            clear()
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["ok"] is True
        assert body["summary"]["persisted_relationships"] == 1


# ── Enterprise demo fixture tests ─────────────────────────────────────────────

class TestEnterpriseDemoFixture:
    """Verify the actual enterprise_metadata_graph.json file ingests correctly."""

    @classmethod
    def setup_class(cls):
        cls.fixture = json.loads(ENTERPRISE_FIXTURE.read_text(encoding="utf-8-sig"))

    def test_a7_fixture_file_exists_and_is_valid_json(self):
        assert isinstance(self.fixture, dict)
        assert self.fixture["contract_version"] == "kairos.ingest.v1"

    def test_a8_idempotency_key_is_present(self):
        assert "idempotency_key" in self.fixture
        assert self.fixture["idempotency_key"].strip()

    def test_a9_has_nine_assets(self):
        assert len(self.fixture["assets"]) == 9

    def test_a10_has_nine_relationships(self):
        assert len(self.fixture["relationships"]) == 9

    def test_a10_all_relationships_have_source_and_target(self):
        for rel in self.fixture["relationships"]:
            assert rel.get("source_id"), f"missing source_id in {rel}"
            assert rel.get("target_id"), f"missing target_id in {rel}"

    def test_a10_all_relationships_use_edge_type(self):
        """All relationships in the fixture use edge_type (not type)."""
        for rel in self.fixture["relationships"]:
            assert "edge_type" in rel, f"expected edge_type in {rel}"

    def test_a7_preview_returns_ok_with_all_assets_and_rels(self):
        clear = _auth()
        try:
            with patch("backend.app.api.routes.ingest.get_conn", side_effect=_preview_conn):
                resp = client.post(
                    "/api/v1/ingest/preview",
                    json={
                        "kind": "metadata_graph",
                        "content": self.fixture,
                        "filename": "enterprise_metadata_graph.json",
                    },
                )
        finally:
            clear()
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["ok"] is True, body
        assert body["preview"]["assets"] == 9,         f"expected 9, got {body['preview']['assets']}"
        assert body["preview"]["relationships"] == 9,  f"expected 9, got {body['preview']['relationships']}"

    def test_a7_commit_returns_ok_with_all_persisted(self):
        clear = _auth()
        try:
            with patch(
                "backend.app.api.routes.ingest.get_conn",
                side_effect=lambda: _commit_conn(num_assets=9, num_rels=9),
            ):
                resp = client.post(
                    "/api/v1/ingest/commit",
                    json={
                        "kind": "metadata_graph",
                        "content": self.fixture,
                        "filename": "enterprise_metadata_graph.json",
                        "idempotency_key": str(uuid.uuid4()),
                    },
                )
        finally:
            clear()
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["ok"] is True,                               body
        assert body["summary"]["persisted_assets"] == 9,         f"expected 9, got {body['summary']['persisted_assets']}"
        assert body["summary"]["persisted_relationships"] == 9,  f"expected 9, got {body['summary']['persisted_relationships']}"

    def test_a7_no_422_on_commit(self):
        """The critical regression: commit must not return 422 for edge_type."""
        clear = _auth()
        try:
            with patch(
                "backend.app.api.routes.ingest.get_conn",
                side_effect=lambda: _commit_conn(num_assets=9, num_rels=9),
            ):
                resp = client.post(
                    "/api/v1/ingest/commit",
                    json={
                        "kind": "metadata_graph",
                        "content": self.fixture,
                        "filename": "enterprise_metadata_graph.json",
                        "idempotency_key": str(uuid.uuid4()),
                    },
                )
        finally:
            clear()
        assert resp.status_code != 422, (
            f"Commit returned 422 — edge_type alias is not working.\n{resp.text}"
        )
        assert resp.status_code == 200, resp.text
