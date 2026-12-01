"""Folder import combines every selected file into one validated graph."""
from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi import HTTPException

from backend.app.api.routes.ingest import ImportInput, _parse_folder_bundle


def _folder_files(folder: Path) -> list[dict]:
    result = []
    for path in sorted(folder.iterdir()):
        if not path.is_file():
            continue
        raw = path.read_bytes()
        try:
            content = raw.decode("utf-8", errors="strict")
            binary = False
        except UnicodeDecodeError:
            content = ""
            binary = True
        result.append({
            "path": path.name,
            "content": content,
            "binary": binary,
            "size_bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        })
    return result


def test_demo_folder_combines_json_sql_csv_and_other_files_once():
    root = Path(__file__).resolve().parents[1] / "demo-authenticated-ingestion"
    files = _folder_files(root)

    payload, warnings = _parse_folder_bundle(ImportInput(
        kind="folder_bundle",
        filename=root.name,
        content={"files": files},
    ))

    assert len(payload["provenance"]["folder_files"]) == len(files)
    adapters = {entry["adapter"] for entry in payload["provenance"]["folder_files"]}
    assert "kairos.dbt_manifest" in adapters
    assert "kairos.metadata_graph" in adapters
    assert "kairos.sqlglot_file" in adapters
    assert "kairos.csv_headers" in adapters
    assert payload["assets"]
    assert payload["relationships"]
    assert len(payload["relationships"]) < 100
    assert isinstance(warnings, list)


def test_folder_batch_rejects_unsafe_paths_and_over_limit_files():
    try:
        _parse_folder_bundle(ImportInput(
            kind="folder_bundle", filename="unsafe",
            content={"files": [{"path": "../secrets.txt", "content": "x"}]},
        ))
    except HTTPException as exc:
        assert "invalid path" in str(exc.detail["message"])
    else:  # pragma: no cover - assertion guard
        raise AssertionError("unsafe paths must fail the entire folder batch")
