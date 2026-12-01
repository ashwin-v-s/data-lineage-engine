from __future__ import annotations

import importlib.util
import json
from pathlib import Path


MODULE_PATH = Path(__file__).parents[1] / "desktop-connector" / "kairos_connector.py"
spec = importlib.util.spec_from_file_location("kairos_connector", MODULE_PATH)
connector = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(connector)


def test_scanner_returns_relative_metadata_and_detects_binary(tmp_path):
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "orders.sql").write_text("select 1", encoding="utf-8")
    (tmp_path / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "secret.txt").write_text("ignored", encoding="utf-8")

    bundle = connector.scan_folder(tmp_path)

    assert [item["path"] for item in bundle["files"]] == ["image.png", "models/orders.sql"]
    assert bundle["files"][0]["binary"] is True
    assert bundle["files"][0]["content"] == ""
    assert bundle["files"][1]["content"] == "select 1"
    assert len(bundle["files"][1]["sha256"]) == 64
    assert "tmp_path" not in json.dumps(bundle)


def test_scanner_rejects_file_over_limit(tmp_path, monkeypatch):
    (tmp_path / "large.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(connector, "MAX_FILE_BYTES", 0)
    try:
        connector.scan_folder(tmp_path)
    except ValueError as exc:
        assert "512 KiB" in str(exc)
    else:
        raise AssertionError("oversized file should be rejected")


def test_ingest_scope_is_limited_to_preview_and_commit():
    from backend.app.services.api_keys import path_allowed

    assert path_allowed("/api/v1/ingest/preview", ("ingest",), "POST")
    assert path_allowed("/api/v1/ingest/commit", ("ingest",), "POST")
    assert not path_allowed("/api/v1/catalog", ("ingest",), "GET")
    assert not path_allowed("/api/v1/api-keys", ("ingest",), "GET")
    assert not path_allowed("/api/v1/ingest/openlineage", ("ingest",), "POST")
    assert not path_allowed("/api/v1/webhooks", ("ingest",), "POST")
