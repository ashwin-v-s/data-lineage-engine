"""
OpenLineage runtime evidence ingestion.
──────────────────────────────────────
POST /api/v1/ingest/openlineage           validate + persist one event or a batch
POST /api/v1/ingest/openlineage/preview   validate + describe without writes

Both endpoints require an authenticated workspace: the persistence path writes
into workspace-scoped tables, so an unauthenticated producer cannot be given a
workspace implicitly. Two credentials are accepted:

  * a signed-in user session (`Authorization: Bearer <supabase token>`, or a
    Kairos API key), which carries its own workspace; and
  * the server-side ``KAIROS_OPENLINEAGE_WEBHOOK_SECRET`` bearer secret used by
    external schedulers, scoped to ``KAIROS_OPENLINEAGE_WORKSPACE_ID``.

External producers that cannot send a bearer token can instead sign the raw
body with ``KAIROS_WEBHOOK_SIGNING_SECRET`` and send
``X-Kairos-Signature: sha256=<hex-hmac-sha256>``. A signed request is scoped to
``KAIROS_OPENLINEAGE_WORKSPACE_ID`` exactly like the shared-secret path, and a
present-but-invalid signature is rejected instead of falling back to a session.

The secret paths exist only when the matching variables are configured;
otherwise the endpoint requires a normal user session.

Rules (from Architecture Pack §12 and handout G1/A1) live in
``backend/app/services/openlineage_ingest.py`` — this module only handles the
HTTP contract. In short:

  1. Every accepted event is stored immutably in raw_event, once.
  2. COMPLETE events produce RUNTIME_POSITIVE evidence (dataset granularity).
  3. Missing events, duplicates and non-COMPLETE events never create negative
     evidence. Absence is not stored.
  4. No cartesian edge: a dataset edge is created only when the event names
     exactly one output.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials
from psycopg2.extras import Json, RealDictCursor
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from backend.app.api.errors import api_error
from backend.app.auth import require_user
from backend.app.db import (
    current_workspace_id,
    get_conn,
    reset_workspace_id,
    set_workspace_id,
)

logger = logging.getLogger("kairos.api")
from backend.app.identity.canonical_ids import canonical_import_identity
from backend.app.services.openlineage_ingest import (
    MAX_BATCH_SIZE,
    ingest_openlineage_events,
    summarize_batch,
)
from ingestion.static_files import parse_static_file
from ingestion.metadata_graph import parse_metadata_graph

router = APIRouter(prefix="/ingest", tags=["ingestion"])


async def _extract_events(request: Request):
    """Return ``(raw_events, error_response)`` from an OpenLineage body."""
    try:
        body = await request.json()
    except Exception:
        return None, api_error(request, "Request body must be valid JSON", 400, "INVALID_JSON")
    if not isinstance(body, dict):
        return None, api_error(request, "Request body must be a JSON object", 400, "INVALID_PAYLOAD")

    if isinstance(body.get("events"), list):
        raw_events = body["events"]
    elif "eventType" in body:
        raw_events = [body]
    else:
        return None, api_error(
            request,
            'Provide either a single OpenLineage event object or {"events": [...]}',
            400,
            "INVALID_PAYLOAD",
        )
    if len(raw_events) > MAX_BATCH_SIZE:
        return None, api_error(
            request,
            f"Batch size exceeds limit of {MAX_BATCH_SIZE} events per request",
            413,
            "BATCH_TOO_LARGE",
        )
    return raw_events, None


def _webhook_principal() -> dict | None:
    """Return the configured secret-authenticated principal, if usable."""
    expected = (os.getenv("KAIROS_OPENLINEAGE_WEBHOOK_SECRET") or "").strip()
    workspace = (os.getenv("KAIROS_OPENLINEAGE_WORKSPACE_ID") or "").strip()
    if not expected or not workspace:
        return None
    try:
        workspace = str(uuid.UUID(workspace))
    except (ValueError, AttributeError):
        return None
    return {"id": None, "workspace_id": workspace, "auth": "openlineage_webhook"}


SIGNATURE_HEADER = "x-kairos-signature"
SIGNING_SECRET_ENV = "KAIROS_WEBHOOK_SIGNING_SECRET"


def _signature_secret() -> str:
    return (os.getenv(SIGNING_SECRET_ENV) or "").strip()


def _normalise_signature(value: Optional[str]) -> str:
    raw = (value or "").strip().lower()
    if raw.startswith("sha256="):
        raw = raw.split("=", 1)[1].strip()
    return raw


def _signature_principal() -> Optional[dict]:
    """Workspace a signature-verified producer may write to.

    A signed request is authorised by its own secret, so it does not need the
    shared bearer secret to be configured. It still needs exactly one workspace
    to write into; without that the server cannot scope the write safely.
    """
    workspace = (os.getenv("KAIROS_OPENLINEAGE_WORKSPACE_ID") or "").strip()
    if not workspace:
        return None
    try:
        workspace = str(uuid.UUID(workspace))
    except (ValueError, AttributeError):
        return None
    return {"id": None, "workspace_id": workspace, "auth": "openlineage_signature"}


async def _signature_state(request: Request) -> Optional[tuple[bool, str]]:
    """Verify an ``X-Kairos-Signature`` HMAC when the caller sends one.

    Returns ``None`` when the header is absent, so session and shared-secret
    callers are unaffected. Returns ``(ok, reason)`` otherwise; the reason is a
    short diagnostic that never includes the secret or the expected digest.
    """
    header = request.headers.get(SIGNATURE_HEADER)
    if header is None or not header.strip():
        return None
    secret = _signature_secret()
    if not secret:
        return False, "Webhook signature verification is not configured on this server"
    body = await request.body()
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    provided = _normalise_signature(header)
    if not provided or not secrets.compare_digest(provided, expected):
        return False, "Webhook signature does not match the request body"
    return True, ""


async def openlineage_producer(request: Request) -> AsyncGenerator[dict, None]:
    """Authorize an OpenLineage producer via signature, webhook secret or session.

    The secret is compared in constant time and only accepted when the server
    has both a secret and the single workspace it may write to. A signed-in
    session is validated by the standard ``require_user`` dependency, so API
    keys and Supabase tokens keep working unchanged. A request that carries an
    ``X-Kairos-Signature`` header must carry a valid one: an invalid signature
    never falls through to an ambient session.
    """
    signature = await _signature_state(request)
    if signature is not None:
        ok, reason = signature
        if not ok:
            raise HTTPException(status_code=401, detail=reason)
        signed_principal = _signature_principal()
        if signed_principal is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "A verified webhook signature needs "
                    "KAIROS_OPENLINEAGE_WORKSPACE_ID to scope the write"
                ),
            )
        token = set_workspace_id(signed_principal["workspace_id"])
        try:
            yield {**signed_principal, "auth": "openlineage_signature"}
        finally:
            reset_workspace_id(token)
        return

    authorization = request.headers.get("authorization", "")
    supplied = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
    principal = _webhook_principal()
    expected = (os.getenv("KAIROS_OPENLINEAGE_WEBHOOK_SECRET") or "").strip()
    if principal and supplied and secrets.compare_digest(supplied, expected):
        token = set_workspace_id(principal["workspace_id"])
        try:
            yield principal
        finally:
            reset_workspace_id(token)
        return

    credentials = (
        HTTPAuthorizationCredentials(scheme="Bearer", credentials=supplied)
        if supplied
        else None
    )
    async for user in require_user(request, credentials):
        yield user


def _store_openlineage_events(raw_events: list[Any], workspace_id: str | None) -> dict[str, Any]:
    """Persist a batch on a worker thread, with the workspace bound explicitly.

    ``get_conn`` resolves the workspace from a ContextVar. A worker thread
    starts from a copy of the caller's context, but re-binding the id here keeps
    the write scoped even if that copy is lost. All blocking psycopg2 work stays
    off the event loop, so one slow ingest cannot stall other requests.
    """
    token = set_workspace_id(workspace_id) if workspace_id else None
    try:
        with get_conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                return ingest_openlineage_events(cur, raw_events)
    finally:
        if token is not None:
            reset_workspace_id(token)


@router.post(
    "/openlineage/preview",
    summary="Validate and preview OpenLineage events without writing",
    description=(
        "Returns the normalized producer, event type, event time, job, run id and "
        "input/output datasets with validation warnings. No database writes."
    ),
)
async def preview_openlineage(request: Request, producer: dict = Depends(openlineage_producer)):
    raw_events, error = await _extract_events(request)
    if error is not None:
        return error
    summary = summarize_batch(raw_events)
    summary["ok"] = True
    summary["writes"] = 0
    return summary


@router.post(
    "/openlineage",
    summary="Ingest one or more OpenLineage runtime events",
    description=(
        "Stores events immutably, records the job and run, and normalizes "
        "COMPLETE events into RUNTIME_POSITIVE dataset evidence plus an observed "
        "lineage relationship. Non-COMPLETE events do not produce evidence."
    ),
)
async def ingest_openlineage(request: Request, producer: dict = Depends(openlineage_producer)) -> JSONResponse:
    raw_events, error = await _extract_events(request)
    if error is not None:
        return error
    if not raw_events:
        return JSONResponse(
            status_code=200,
            content={
                "accepted": 0, "duplicate": 0, "skipped": 0,
                "evidence_created": 0, "edges_created": 0, "runs_written": 0,
                "diagnostics": ["Empty event batch."],
            },
        )
    workspace_id = producer.get("workspace_id") or current_workspace_id()
    try:
        result = await run_in_threadpool(
            _store_openlineage_events, raw_events, workspace_id
        )
    except Exception:
        # The driver message can carry host, user or table detail. Log it with the
        # request id and give the caller a stable message instead.
        logger.exception(
            "OpenLineage ingest storage failure request_id=%s",
            getattr(request.state, "request_id", None),
        )
        return api_error(
            request,
            "Ingestion storage is temporarily unavailable. Retry, or share the request ID with support.",
            503,
            "STORAGE_UNAVAILABLE",
        )
    return JSONResponse(status_code=200, content=result)


# Authenticated preview and explicit commit for static metadata imports.
_RUN_COLUMNS = """
    id::text AS id,
    source_kind,
    source_ref,
    content_sha256,
    contract_version,
    adapter_name,
    adapter_version,
    status,
    result_summary,
    to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"') AS created_at
"""


class ImportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["metadata_graph", "sql_file", "dbt_manifest", "dbt_run_results", "folder_bundle",
                   "mlflow_run", "rag_trace", "postgres_query_log", "file_inventory", "csv_headers"]
    filename: str = Field(default="upload", min_length=1, max_length=255)
    content: Any
    source_revision: str | None = Field(default=None, max_length=512)


class CommitInput(ImportInput):
    idempotency_key: str = Field(min_length=1, max_length=256)


def _resolve_kind(kind: str, content: Any) -> str:
    """Accept a file inventory that a client labelled as a metadata graph.

    Clients detect the format from the file itself at the calling site, so an
    inventory document that also carries ``contract_version`` can be submitted
    as ``metadata_graph``.  When the payload has a ``files`` array and no
    ``assets`` array only the inventory adapter can read it, so use that rather
    than rejecting the import with ASSETS_REQUIRED.
    """
    if kind != "metadata_graph":
        return kind
    data: Any = content
    if isinstance(data, (bytes, bytearray, str)):
        try:
            data = json.loads(data)
        except (TypeError, ValueError):
            return kind
    if (
        isinstance(data, dict)
        and isinstance(data.get("files"), list)
        and not isinstance(data.get("assets"), list)
    ):
        return "file_inventory"
    return kind


def _parse_folder_bundle(request: ImportInput):
    """Parse every supplied folder file and combine its assets and edges."""
    content = request.content
    files = content.get("files") if isinstance(content, dict) else None
    if not isinstance(files, list) or not files or len(files) > 500:
        raise HTTPException(422, detail={"message": "Folder batch must contain between 1 and 500 files."})

    assets: list[dict[str, Any]] = []
    relationships: list[dict[str, Any]] = []
    asset_by_identity: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    file_summaries: list[dict[str, str]] = []
    dbt_run_artifacts: list[dict[str, Any]] = []
    warnings: list[dict[str, str]] = []
    seen_qnames: set[str] = set()
    seen_paths: set[str] = set()

    for index, entry in enumerate(sorted(files, key=lambda item: str(item.get("path", "")) if isinstance(item, dict) else "")):
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or not isinstance(entry.get("content"), str):
            raise HTTPException(422, detail={"message": f"Folder file {index + 1} must include a relative path and text content."})
        path = entry["path"].replace("\\", "/")
        text_content = entry["content"].lstrip("\ufeff")
        binary_file = entry.get("binary") is True
        declared_size = entry.get("size_bytes", len(text_content.encode("utf-8")))
        declared_hash = entry.get("sha256")
        if (not path or len(path) > 500 or path.startswith("/") or re.match(r"^[A-Za-z]:", path)
                or ".." in path.split("/") or not isinstance(declared_size, int) or isinstance(declared_size, bool) or declared_size < 0
                or declared_size > 512 * 1024 or (not binary_file and len(text_content.encode("utf-8")) > 512 * 1024)
                or (declared_hash is not None and not re.fullmatch(r"[0-9a-fA-F]{64}", str(declared_hash)))):
            raise HTTPException(413, detail={"message": f"Folder file {path or index + 1} has an invalid path or exceeds the 512 KiB per-file limit."})
        if path in seen_paths:
            raise HTTPException(422, detail={"message": f"Folder batch contains the same path more than once: {path}."})
        seen_paths.add(path)

        extension = path.rsplit("/", 1)[-1].rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
        file_kind = "metadata_graph"
        parsed_content: Any = text_content
        parsed_json: Any = None
        if binary_file:
            file_kind = "file_artifact"
        elif extension == "sql":
            file_kind = "sql_file"
        elif extension == "csv":
            file_kind = "csv_headers"
        elif extension == "json":
            try:
                parsed_json = json.loads(text_content)
            except (TypeError, ValueError):
                parsed_json = None
            if isinstance(parsed_json, dict) and isinstance(parsed_json.get("nodes"), dict) and isinstance(parsed_json.get("sources"), dict):
                file_kind = "dbt_manifest"
            elif isinstance(parsed_json, dict) and isinstance(parsed_json.get("results"), list) and isinstance(parsed_json.get("metadata"), dict):
                file_kind = "dbt_run_results"
            elif isinstance(parsed_json, dict) and isinstance(parsed_json.get("assets"), list):
                file_kind = "metadata_graph"
            else:
                file_kind = "file_artifact"
                parsed_content = text_content
        else:
            file_kind = "file_artifact"

        artifact_adapter = None
        if file_kind == "dbt_run_results":
            run_result = parse_static_file(file_kind, parsed_content, filename=path)
            if not run_result.ok or not run_result.payload:
                details = [diagnostic.as_dict() for diagnostic in run_result.diagnostics]
                raise HTTPException(422, detail={"message": f"Folder import stopped because {path} could not be parsed.", "diagnostics": details})
            dbt_run_artifacts.append(run_result.payload)
            warnings.extend(warning.as_dict() for warning in run_result.warnings)
            artifact_adapter = run_result.payload["provenance"].get("adapter")
            file_kind = "file_artifact"

        if file_kind == "file_artifact":
            digest = str(declared_hash or hashlib.sha256(text_content.encode("utf-8")).hexdigest()).lower()
            parent = path.rsplit("/", 1)[0] if "/" in path else "root"
            filename = path.rsplit("/", 1)[-1]
            parsed = parse_metadata_graph({
                "contract_version": "kairos.ingest.v1",
                "source": {"kind": "upload", "ref": f"folder:{request.filename}"},
                "assets": [{
                    "id": f"folder-file:{digest}",
                    "qualified_name": f"folder:///{path}",
                    "namespace": "local-folder",
                    "name": filename,
                    "type": "file",
                    "kind": "source",
                    "metadata": {"path": path, "format": extension or "unknown", "size_bytes": declared_size, "sha256": digest, "binary": binary_file, "schema": f"folder/{parent}"},
                }],
                "relationships": [], "runs": [], "evidence": [],
            }, filename=filename)
        else:
            parsed = parse_static_file(file_kind, parsed_content, filename=path)
        if not parsed.ok or not parsed.payload:
            details = [diagnostic.as_dict() for diagnostic in parsed.diagnostics]
            raise HTTPException(422, detail={"message": f"Folder import stopped because {path} could not be parsed.", "diagnostics": details})

        source_assets = parsed.payload["assets"]
        source_ids: dict[str, str] = {}
        for asset in source_assets:
            database, schema, asset_type = canonical_import_identity(asset)
            identity_kind = asset_type.upper()
            if identity_kind in {"SOURCE", "TABLE", "VIEW", "MODEL", "SEED", "SNAPSHOT", "MATERIALIZED_VIEW"}:
                identity_kind = "DATASET"
            identity = (database.casefold(), schema.casefold(), str(asset.get("name", "")).casefold(), identity_kind)
            existing = asset_by_identity.get(identity)
            if existing is None:
                existing = dict(asset)
                existing["id"] = f"folder-asset:{len(assets)}"
                qname = str(existing.get("qualified_name") or existing.get("name"))
                base_qname, suffix = qname, 2
                while qname in seen_qnames:
                    qname = f"{base_qname}#{suffix}"
                    suffix += 1
                existing["qualified_name"] = qname
                seen_qnames.add(qname)
                asset_by_identity[identity] = existing
                assets.append(existing)
            else:
                old_meta = existing.get("metadata") if isinstance(existing.get("metadata"), dict) else {}
                new_meta = asset.get("metadata") if isinstance(asset.get("metadata"), dict) else {}
                merged = {**old_meta, **new_meta}
                if isinstance(old_meta.get("tags"), list) or isinstance(new_meta.get("tags"), list):
                    old_tags = old_meta.get("tags") if isinstance(old_meta.get("tags"), list) else []
                    new_tags = new_meta.get("tags") if isinstance(new_meta.get("tags"), list) else []
                    merged["tags"] = sorted({tag for tag in old_tags + new_tags if isinstance(tag, str)})
                old_columns = old_meta.get("columns", [])
                new_columns = new_meta.get("columns", [])
                if isinstance(old_columns, list) or isinstance(new_columns, list):
                    by_name = {c.get("name", "").casefold(): c for c in old_columns if isinstance(c, dict) and c.get("name")}
                    by_name.update({c.get("name", "").casefold(): c for c in new_columns if isinstance(c, dict) and c.get("name")})
                    merged["columns"] = list(by_name.values())
                existing["metadata"] = merged
                if not existing.get("description") and asset.get("description"):
                    existing["description"] = asset["description"]
            source_ids[str(asset["id"])] = existing["id"]
        for relationship in parsed.payload["relationships"]:
            relationships.append({
                **relationship,
                "source_id": source_ids[relationship["source_id"]],
                "target_id": source_ids[relationship["target_id"]],
            })
        file_summaries.append({
            "path": path,
            "adapter": artifact_adapter or parsed.payload["provenance"].get("adapter", "file_artifact"),
            "sha256": str(declared_hash or hashlib.sha256(text_content.encode("utf-8")).hexdigest()).lower(),
        })
        warnings.extend(warning.as_dict() for warning in parsed.warnings)

    deduped_relationships: list[dict[str, Any]] = []
    edge_keys: set[tuple[str, str, str, str, str]] = set()
    for edge in relationships:
        key = (edge["source_id"], edge["target_id"], edge.get("edge_type", ""), edge.get("source_column", ""), edge.get("target_column", ""))
        if key not in edge_keys:
            edge_keys.add(key)
            deduped_relationships.append(edge)
    combined = parse_metadata_graph({
        "contract_version": "kairos.ingest.v1",
        "source": {"kind": "upload", "ref": f"folder:{request.filename}"},
        "assets": assets,
        "relationships": deduped_relationships,
        "runs": [], "evidence": [],
    }, filename=f"{request.filename}-folder-bundle.json")
    if not combined.ok or not combined.payload:
        raise HTTPException(422, detail={"message": "Folder files could not be combined into one catalog import.", "diagnostics": [d.as_dict() for d in combined.diagnostics]})
    combined.payload["provenance"]["adapter"] = "kairos.folder_bundle"
    combined.payload["provenance"]["folder_files"] = file_summaries
    combined.payload["dbt_run_results"] = dbt_run_artifacts
    combined.payload["provenance"]["content_sha256"] = hashlib.sha256(
        json.dumps(file_summaries, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return combined.payload, warnings + [warning.as_dict() for warning in combined.warnings]


def _parse(request: ImportInput):
    if request.kind == "folder_bundle":
        return _parse_folder_bundle(request)
    result = parse_static_file(
        _resolve_kind(request.kind, request.content), request.content, filename=request.filename,
        source_revision=request.source_revision,
    )
    if not result.ok:
        raise HTTPException(
            status_code=422,
            detail={"message": "Import validation failed", "diagnostics": [d.as_dict() for d in result.diagnostics]},
        )
    assert result.payload is not None
    if _resolve_kind(request.kind, request.content) == "dbt_run_results":
        artifact = result.payload
        payload = {
            "contract_version": "kairos.ingest.v1",
            "source": {"kind": "dbt", "ref": artifact.get("invocation_id") or request.filename},
            "assets": [],
            "relationships": [],
            "runs": [],
            "evidence": [],
            "provenance": artifact["provenance"],
            "dbt_run_results": [artifact],
        }
        return payload, [warning.as_dict() for warning in result.warnings]
    return result.payload, [warning.as_dict() for warning in result.warnings]


def _declared_valid_from(payload: dict[str, Any]) -> datetime | None:
    """Return source-declared valid time from the adapter provenance.

    dbt manifests declare ``metadata.generated_at``.  It is the moment the
    dependency graph was generated, so it is a real source-provided valid time,
    not an inference from the ingestion clock.
    """
    provenance = payload.get("provenance")
    if not isinstance(provenance, dict):
        return None
    raw = provenance.get("dbt_generated_at")
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        value = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _summary(payload: dict[str, Any], warnings: list[dict[str, str]]) -> dict[str, Any]:
    summary = {
        "contract_version": payload["contract_version"],
        "assets": len(payload["assets"]),
        "relationships": len(payload["relationships"]),
        "columns": sum(len(a.get("metadata", {}).get("columns", [])) for a in payload["assets"]),
        "warnings": warnings,
        "provenance": payload["provenance"],
    }
    run_artifacts = payload.get("dbt_run_results", [])
    if isinstance(run_artifacts, list) and run_artifacts:
        summary["dbt_runs"] = len(run_artifacts)
        summary["dbt_results"] = sum(
            int(item.get("counts", {}).get("total", 0))
            for item in run_artifacts if isinstance(item, dict)
        )
    return summary


def _persist_dbt_run_artifacts(cur, artifacts: list[dict[str, Any]]) -> int:
    """Store generated dbt run outcomes in Kairos Pipeline Runs.

    run_results proves whether dbt nodes ran and their outcomes. It does not
    carry enough information to claim input/output lineage, so this helper
    writes only job/run rows; OpenLineage COMPLETE events provide observed
    dataset boundaries separately.
    """
    persisted = 0
    for artifact in artifacts:
        invocation_id = artifact.get("invocation_id")
        if not isinstance(invocation_id, str) or not invocation_id.strip():
            continue
        invocation_id = invocation_id.strip()
        project_name = artifact.get("project_name")
        project_name = project_name.strip() if isinstance(project_name, str) and project_name.strip() else "dbt-project"
        results = artifact.get("results") if isinstance(artifact.get("results"), list) else []
        counts = artifact.get("counts") if isinstance(artifact.get("counts"), dict) else {}
        failed = int(counts.get("error", 0) or 0) > 0 or any(
            str(item.get("status", "")).lower() in {"error", "fail", "runtime error"}
            for item in results if isinstance(item, dict)
        )
        def timestamp(value: Any) -> datetime | None:
            if not isinstance(value, str) or not value.strip():
                return None
            try:
                parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            except ValueError:
                return None
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

        starts = [timestamp(item.get("started_at")) for item in results if isinstance(item, dict)]
        finishes = [timestamp(item.get("completed_at")) for item in results if isinstance(item, dict)]
        started_at = min((value for value in starts if value is not None), default=None)
        completed_at = max(
            (value for value in finishes if value is not None),
            default=timestamp(artifact.get("generated_at")),
        )
        cur.execute(
            """
            INSERT INTO job (namespace, name)
            VALUES (%s, %s)
            ON CONFLICT (workspace_id, namespace, name)
            DO UPDATE SET name = EXCLUDED.name
            RETURNING id::text AS id
            """,
            ("dbt", f"{project_name}.build"),
        )
        job_id = cur.fetchone()["id"]
        cur.execute(
            """
            INSERT INTO execution_run (run_id, job_id, status, started_at, completed_at)
            VALUES (%s, %s::uuid, %s, %s::timestamptz, %s::timestamptz)
            ON CONFLICT (workspace_id, run_id) DO UPDATE SET
                job_id = EXCLUDED.job_id,
                status = EXCLUDED.status,
                started_at = COALESCE(execution_run.started_at, EXCLUDED.started_at),
                completed_at = COALESCE(EXCLUDED.completed_at, execution_run.completed_at)
            """,
            (invocation_id, job_id, "failed" if failed else "completed", started_at, completed_at),
        )
        persisted += 1
    return persisted


@router.post("/preview")
def preview_import(request: ImportInput, user: dict = Depends(require_user)):
    """Validate and normalize an import without database writes."""
    payload, warnings = _parse(request)
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT to_regclass('public.import_run') AS import_run")
            commit_ready = bool(cur.fetchone()["import_run"])
    return {
        "ok": True,
        "preview": _summary(payload, warnings),
        "normalized": payload,
        "commit_ready": commit_ready,
        "commit_blocker": None if commit_ready else "The import-run migration is not installed in this Supabase project.",
    }


def _ensure_column(cur, dataset_id: str, column_name: str) -> str:
    """Return the column_record id, creating the column when absent."""
    cur.execute(
        """
        INSERT INTO column_record (dataset_id, schema_version, column_name)
        VALUES (%s::uuid, 'v1', %s)
        ON CONFLICT (dataset_id, schema_version, column_name) DO NOTHING
        RETURNING id::text AS id
        """,
        (dataset_id, column_name),
    )
    row = cur.fetchone()
    if row:
        return row["id"]
    cur.execute(
        """
        SELECT id::text AS id FROM column_record
        WHERE dataset_id = %s::uuid AND schema_version = 'v1' AND column_name = %s
        LIMIT 1
        """,
        (dataset_id, column_name),
    )
    return cur.fetchone()["id"]


def _insert_asset(cur, asset: dict[str, Any], source_kind: str, source_ref: str) -> str:
    namespace = str(asset.get("namespace") or "general")
    name = str(asset.get("name") or asset["qualified_name"].rsplit("/", 1)[-1])
    database_name, schema_name, asset_type = canonical_import_identity(asset)
    metadata = asset.get("metadata", {})
    if not isinstance(metadata, dict):
        metadata = {}
    cur.execute(
        """
        SELECT public.kairos_upsert_dataset(%s, %s, %s, %s, %s, %s, %s, %s)::text AS id
        """,
        (
            source_kind, namespace, database_name, schema_name, name, asset_type,
            asset.get("description") or metadata.get("description"),
            metadata.get("tags") or [],
        ),
    )
    dataset_id = cur.fetchone()["id"]
    # Preserve source declarations as metadata; they are not Kairos identity
    # assignments. In particular, dbt owner strings/IDs must not populate the
    # workspace's assigned owner columns.
    cur.execute(
        """
        UPDATE dataset
           SET database_name = COALESCE(NULLIF(%s, ''), database_name),
               source_metadata = COALESCE(source_metadata, '{}'::jsonb) || %s::jsonb
         WHERE id = %s::uuid
        """,
        (database_name, json.dumps(metadata, default=str), dataset_id),
    )
    columns = metadata.get("columns", [])
    for column in columns if isinstance(columns, list) else []:
        if not isinstance(column, dict) or not isinstance(column.get("name"), str):
            continue
        cur.execute(
            """
            INSERT INTO column_record (dataset_id, column_name, data_type)
            VALUES (%s::uuid, %s, %s)
            ON CONFLICT (dataset_id, schema_version, column_name)
            DO UPDATE SET data_type = EXCLUDED.data_type
            """,
            (dataset_id, column["name"], column.get("data_type")),
        )
    return dataset_id


@router.post("/commit")
def commit_import(request: CommitInput, user: dict = Depends(require_user)):
    """Revalidate and atomically persist assets, declared edges, and provenance."""
    return _commit_import(request, user, source_kind="upload")


def _commit_import(
    request: CommitInput,
    user: dict,
    *,
    source_kind: Literal["upload", "github"] = "upload",
    trusted_source_ref: str | None = None,
):
    """Shared persistence implementation; non-upload origins are server-verified."""
    payload, warnings = _parse(request)
    content_hash = payload["provenance"]["content_sha256"]
    source_ref = trusted_source_ref or payload["source"].get("ref") or payload["provenance"].get("original_filename") or ""
    summary = _summary(payload, warnings)
    declared_valid_from = _declared_valid_from(payload)
    effective_time_status = "KNOWN" if declared_valid_from else "UNKNOWN"

    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT to_regclass('public.import_run') AS import_run")
            if not cur.fetchone()["import_run"]:
                raise HTTPException(
                    status_code=503,
                    detail="Ingestion storage is not installed. The reviewed import-run migration must be applied first.",
                )
            actor_user_id = user.get("id") or user.get("sub")
            if user.get("auth") == "api_key":
                cur.execute(
                    "SELECT created_by::text AS created_by FROM workspace_api_key WHERE id = %s::uuid AND workspace_id = current_setting('kairos.workspace_id', true)::uuid",
                    (str(user.get("api_key_id")),),
                )
                key_owner = cur.fetchone()
                if not key_owner:
                    raise HTTPException(status_code=401, detail="The connector key is no longer active.")
                actor_user_id = key_owner["created_by"]
            cur.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(current_setting('kairos.workspace_id', true) || ':' || %s, 0))",
                (request.idempotency_key,),
            )
            cur.execute(
                "SELECT id::text, content_sha256, result_summary, status FROM import_run WHERE idempotency_key = %s LIMIT 1",
                (request.idempotency_key,),
            )
            existing = cur.fetchone()
            if existing:
                if existing["content_sha256"] != content_hash:
                    raise HTTPException(status_code=409, detail="This idempotency key was already used for different content.")
                return {
                    "ok": True, "replayed": True, "import_id": existing["id"],
                    "status": existing["status"], "summary": existing["result_summary"],
                }

            cur.execute(
                """
                INSERT INTO import_run
                    (actor_user_id, idempotency_key, source_kind, source_ref,
                     content_sha256, contract_version, adapter_name, adapter_version,
                     status, result_summary)
                VALUES (%s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id::text
                """,
                (
                    actor_user_id, request.idempotency_key, source_kind, source_ref,
                    content_hash, payload["contract_version"],
                    payload["provenance"]["adapter"], payload["provenance"]["adapter_version"],
                    "COMMITTED_WITH_WARNINGS" if warnings else "COMMITTED", Json(summary),
                ),
            )
            import_id = cur.fetchone()["id"]
            raw_event_id = f"kairos-import:{import_id}"
            cur.execute(
                "INSERT INTO raw_event (event_id, payload, payload_hash, source_system) VALUES (%s, %s, %s, %s)",
                (raw_event_id, Json(payload), content_hash, source_kind),
            )

            dbt_run_artifacts = payload.get("dbt_run_results", [])
            persisted_dbt_runs = _persist_dbt_run_artifacts(
                cur, dbt_run_artifacts if isinstance(dbt_run_artifacts, list) else []
            )

            dataset_ids: dict[str, str] = {}
            for asset in payload["assets"]:
                dataset_ids[asset["id"]] = _insert_asset(cur, asset, source_kind, source_ref)
            # Materialize dbt-declared domains/products in the authenticated
            # workspace registry. These are source declarations: leave owner
            # assignments null and keep steward approvals as human workflows.
            for asset in payload["assets"]:
                metadata = asset.get("metadata") if isinstance(asset.get("metadata"), dict) else {}
                domain_name = metadata.get("domain")
                product_name = metadata.get("data_product") or metadata.get("meta", {}).get("data_product") if isinstance(metadata.get("meta"), dict) else metadata.get("data_product")
                if not isinstance(domain_name, str) or not domain_name.strip():
                    continue
                cur.execute(
                    """INSERT INTO domain (workspace_id, name, description, created_by)
                       VALUES (current_setting('kairos.workspace_id', true)::uuid, %s, '', %s::uuid)
                       ON CONFLICT (workspace_id, name) DO UPDATE SET name = EXCLUDED.name
                       RETURNING id::text""",
                    (domain_name.strip()[:120], actor_user_id),
                )
                domain_id = cur.fetchone()["id"]
                if isinstance(product_name, str) and product_name.strip():
                    cur.execute(
                        """INSERT INTO data_product (workspace_id, domain_id, name, description, status, created_by)
                           VALUES (current_setting('kairos.workspace_id', true)::uuid, %s::uuid, %s, %s, 'DRAFT', %s::uuid)
                           ON CONFLICT (workspace_id, name) DO UPDATE
                               SET domain_id = COALESCE(data_product.domain_id, EXCLUDED.domain_id)
                           RETURNING id::text""",
                        (domain_id, product_name.strip()[:160], str(metadata.get("description") or "")[:2000], actor_user_id),
                    )
                    product_id = cur.fetchone()["id"]
                    cur.execute(
                        """INSERT INTO product_asset (workspace_id, product_id, dataset_id)
                           VALUES (current_setting('kairos.workspace_id', true)::uuid, %s::uuid, %s::uuid)
                           ON CONFLICT DO NOTHING""",
                        (product_id, dataset_ids[asset["id"]]),
                    )
            for index, relationship in enumerate(payload["relationships"]):
                source_id = dataset_ids[relationship["source_id"]]
                target_id = dataset_ids[relationship["target_id"]]
                edge_type = relationship["edge_type"]
                cur.execute(
                    """
                    INSERT INTO lineage_edge (source_id, target_id, granularity, operator_fingerprint)
                    VALUES (%s::uuid, %s::uuid, 'DATASET', %s)
                    ON CONFLICT DO NOTHING
                    RETURNING id::text
                    """,
                    (source_id, target_id, edge_type),
                )
                edge_row = cur.fetchone()
                if edge_row:
                    edge_id = edge_row["id"]
                else:
                    cur.execute(
                        """
                        SELECT id::text FROM lineage_edge
                        WHERE source_id = %s::uuid AND target_id = %s::uuid
                          AND granularity = 'DATASET'
                          AND operator_fingerprint IS NOT DISTINCT FROM %s
                          AND query_fingerprint IS NULL
                        LIMIT 1
                        """,
                        (source_id, target_id, edge_type),
                    )
                    edge_id = cur.fetchone()["id"]

                evidence_id = f"{import_id}:{index}"
                cur.execute(
                    """
                    INSERT INTO evidence
                        (evidence_id, evidence_type, source_system, source_dataset_id,
                         target_dataset_id, granularity, parser_status, diagnostics, raw_event_id)
                    VALUES (%s, 'STATIC_DEPENDENCY', %s, %s::uuid, %s::uuid,
                            'DATASET', 'SUPPORTED', %s, %s)
                    RETURNING id::text AS id
                    """,
                    (evidence_id, source_kind, source_id, target_id,
                     Json({"classification": "DECLARED_METADATA", "edge_type": edge_type}), raw_event_id),
                )
                normalized_evidence_id = cur.fetchone()["id"]
                cur.execute(
                    """
                    INSERT INTO edge_temporal_version
                        (edge_id, valid_from, effective_time_status, transaction_from,
                         evidence_id, source_system)
                    VALUES (%s::uuid, COALESCE(%s::timestamptz, now()), %s, now(), %s::uuid, %s)
                    """,
                    (edge_id, declared_valid_from, effective_time_status,
                     normalized_evidence_id, source_kind),
                )

                # A static projection carries a column pair; persist it as a
                # COLUMN edge so /column-lineage reads real stored evidence.
                source_column = relationship.get("source_column")
                target_column = relationship.get("target_column")
                if not source_column or not target_column:
                    continue
                source_column_id = _ensure_column(cur, source_id, str(source_column))
                target_column_id = _ensure_column(cur, target_id, str(target_column))
                cur.execute(
                    """
                    INSERT INTO lineage_edge
                        (source_id, target_id, granularity, operator_fingerprint)
                    VALUES (%s::uuid, %s::uuid, 'COLUMN', %s)
                    ON CONFLICT DO NOTHING
                    RETURNING id::text
                    """,
                    (source_column_id, target_column_id, edge_type),
                )
                column_edge = cur.fetchone()
                if column_edge:
                    column_edge_id = column_edge["id"]
                else:
                    cur.execute(
                        """
                        SELECT id::text FROM lineage_edge
                        WHERE source_id = %s::uuid AND target_id = %s::uuid
                          AND granularity = 'COLUMN'
                          AND operator_fingerprint IS NOT DISTINCT FROM %s
                          AND query_fingerprint IS NULL
                        LIMIT 1
                        """,
                        (source_column_id, target_column_id, edge_type),
                    )
                    column_edge_id = cur.fetchone()["id"]

                column_evidence_id = f"{import_id}:col:{index}"
                cur.execute(
                    """
                    INSERT INTO evidence
                        (evidence_id, evidence_type, source_system, source_dataset_id,
                         target_dataset_id, source_column_id, target_column_id,
                         granularity, operator, parser_status, diagnostics, raw_event_id)
                    VALUES (%s, 'STATIC_DEPENDENCY', %s, %s::uuid, %s::uuid,
                            %s::uuid, %s::uuid, 'COLUMN', %s, 'SUPPORTED', %s, %s)
                    RETURNING id::text AS id
                    """,
                    (
                        column_evidence_id, source_kind, source_id, target_id,
                        source_column_id, target_column_id, edge_type,
                        Json({
                            "classification": "DECLARED_METADATA",
                            "source_column": str(source_column),
                            "target_column": str(target_column),
                        }),
                        raw_event_id,
                    ),
                )
                column_evidence_row = cur.fetchone()["id"]
                cur.execute(
                    """
                    INSERT INTO edge_temporal_version
                        (edge_id, valid_from, effective_time_status, transaction_from,
                         evidence_id, source_system)
                    VALUES (%s::uuid, COALESCE(%s::timestamptz, now()), %s, now(), %s::uuid, %s)
                    """,
                    (column_edge_id, declared_valid_from, effective_time_status,
                     column_evidence_row, source_kind),
                )

            summary["persisted_assets"] = len(dataset_ids)
            summary["persisted_relationships"] = len(payload["relationships"])
            summary["persisted_dbt_runs"] = persisted_dbt_runs
            cur.execute("UPDATE import_run SET result_summary = %s WHERE id = %s::uuid", (Json(summary), import_id))

    return {
        "ok": True,
        "replayed": False,
        "import_id": import_id,
        "status": "COMMITTED_WITH_WARNINGS" if warnings else "COMMITTED",
        "summary": summary,
    }


@router.get("/runs")
def list_import_runs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(require_user),
):
    """List the import runs visible to the caller's workspace, newest first."""
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"SELECT {_RUN_COLUMNS} FROM import_run ORDER BY import_run.created_at DESC LIMIT %s OFFSET %s",
                (limit, offset),
            )
            rows = cur.fetchall()
    runs = [dict(row) for row in rows]
    return {"runs": runs, "count": len(runs)}


@router.get("/runs/{import_id}")
def get_import_run(import_id: uuid.UUID, user: dict = Depends(require_user)):
    """Return a single import run from the caller's workspace, or 404."""
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"SELECT {_RUN_COLUMNS} FROM import_run WHERE id = %s::uuid LIMIT 1",
                (str(import_id),),
            )
            row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Import run '{import_id}' not found.")
    return dict(row)
