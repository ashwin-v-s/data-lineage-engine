"""MLflow training lineage adapter for the Kairos ingestion contract.

What this adapter does
──────────────────────
Parses an MLflow run record (from mlflow.entities.Run or the MLflow REST API)
and emits RUNTIME_POSITIVE evidence for training-data → model relationships.

The source is ``run.inputs.dataset_inputs``: each dataset input that was
logged during the training run becomes one observed training edge. The model
artifact (identified by ``run.info.run_id`` + ``run.data.tags['mlflow.log-model.history']``)
is the target.

What it does NOT claim
──────────────────────
  - Training evidence is OBSERVED *for training only*.
  - Column-level propagation between training features and model outputs is
    UNKNOWN — MLflow does not record which features were used at inference.
  - A passing training run does not prove the model is correct or unbiased.

Evidence classification
───────────────────────
  - Training-data → model edges: ``RUNTIME_POSITIVE``, ``evidence_class=OBSERVED_TRAINING``
  - Column-level propagation: not emitted (UNKNOWN by rule)

never_proves sentence (mandatory in any UI rendering this evidence)
────────────────────────────────────────────────────────────────────
  "that every feature contributed at inference, that the model generalises
   to unseen data, that the training data was not poisoned, or that the
   model is correct."

Output format
──────────────
Returns a ``MetadataGraphResult`` with a ``kairos.ingest.v1``-compatible
payload where:
  - Every relationship has ``edge_type = "mlflow_training_input"``
  - Every relationship has ``evidence_class = "OBSERVED_TRAINING"``
  - ``provenance.adapter = "kairos.mlflow"``
  - ``provenance.never_proves`` is set on the payload

Accepted input shapes
──────────────────────
The adapter accepts three equivalent representations of an MLflow run:

1. ``dict`` with MLflow REST API shape:
   {
     "info": {"run_id": "...", "experiment_id": "...", "status": "FINISHED"},
     "data": {
       "params": {"lr": "0.01"},
       "metrics": {"accuracy": 0.94},
       "tags": {"mlflow.log-model.history": "[{\"artifact_path\": \"model\"}]"}
     },
     "inputs": {
       "dataset_inputs": [
         {"dataset": {"name": "training_data", "source": "s3://bucket/data",
                      "source_type": "S3", "schema": null, "profile": null,
                      "digest": "abc123"}, "tags": []}
       ]
     }
   }

2. ``dict`` with flat shape (from mlflow.search_runs() / DataFrame.to_dict()):
   {
     "run_id": "...",
     "status": "FINISHED",
     "params.lr": "0.01",
     "metrics.accuracy": 0.94,
     "tags.mlflow.log-model.history": "[...]",
     "dataset_inputs": [{"name": "training_data", "source": "s3://bucket/data"}]
   }

3. JSON bytes/str encoding either shape above.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from ingestion.metadata_graph import (
    CONTRACT_VERSION,
    MAX_FILE_BYTES,
    Diagnostic,
    MetadataGraphResult,
    _canonical_json,
)

ADAPTER_VERSION = "1.0.0"

NEVER_PROVES = (
    "that every feature contributed at inference, "
    "that the model generalises to unseen data, "
    "that the training data was not poisoned, "
    "or that the model is correct."
)

# MLflow run statuses that indicate a completed training run.
_TERMINAL_OK_STATUSES = frozenset({"FINISHED", "finished"})
# Statuses that mean the run failed or was killed — we still record the attempt
# but the evidence class is OBSERVED_TRAINING_FAILED rather than OBSERVED_TRAINING.
_TERMINAL_FAIL_STATUSES = frozenset({"FAILED", "KILLED", "failed", "killed"})

MAX_DATASET_INPUTS = 100


def _load(source: bytes | str | Mapping[str, Any]) -> tuple[dict[str, Any] | None, bytes | None, Diagnostic | None]:
    if isinstance(source, bytes):
        raw = source
        if len(raw) > MAX_FILE_BYTES:
            return None, None, Diagnostic("FILE_TOO_LARGE",
                f"File exceeds the {MAX_FILE_BYTES // (1024 * 1024)} MiB limit.")
        try:
            document = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as exc:
            return None, None, Diagnostic("INVALID_JSON", f"Could not parse MLflow run JSON: {exc}")
    elif isinstance(source, str):
        try:
            raw = source.encode("utf-8")
            document = json.loads(source)
        except (UnicodeEncodeError, ValueError) as exc:
            return None, None, Diagnostic("INVALID_JSON", f"Could not parse MLflow run JSON: {exc}")
        if len(raw) > MAX_FILE_BYTES:
            return None, None, Diagnostic("FILE_TOO_LARGE",
                f"File exceeds the {MAX_FILE_BYTES // (1024 * 1024)} MiB limit.")
    elif isinstance(source, Mapping):
        document = dict(source)
        try:
            raw = _canonical_json(document)
        except (TypeError, ValueError):
            raw = json.dumps(document, sort_keys=True, default=str).encode("utf-8")
    else:
        return None, None, Diagnostic("INVALID_ROOT", "MLflow run must be a JSON object.")
    if not isinstance(document, dict):
        return None, None, Diagnostic("INVALID_ROOT", "MLflow run must be a JSON object.")
    return document, raw, None


def _extract_run_id(document: dict[str, Any]) -> str:
    """Extract run_id from either the nested or flat shape."""
    info = document.get("info") or {}
    if isinstance(info, dict) and info.get("run_id"):
        return str(info["run_id"]).strip()
    if document.get("run_id"):
        return str(document["run_id"]).strip()
    return ""


def _extract_status(document: dict[str, Any]) -> str:
    info = document.get("info") or {}
    if isinstance(info, dict) and info.get("status"):
        return str(info["status"]).strip()
    return str(document.get("status", "UNKNOWN")).strip()


def _extract_model_artifacts(document: dict[str, Any]) -> list[dict[str, str]]:
    """Extract logged model artifacts from MLflow tags."""
    data = document.get("data") or {}
    tags: dict[str, str] = {}
    if isinstance(data, dict) and isinstance(data.get("tags"), dict):
        tags = data["tags"]
    elif isinstance(document.get("tags"), dict):
        tags = document["tags"]

    # Flatten flat-shape tags like "tags.mlflow.log-model.history"
    for key, val in document.items():
        if key.startswith("tags."):
            tags[key[5:]] = str(val)

    history_raw = tags.get("mlflow.log-model.history", "")
    if not history_raw:
        return []
    try:
        history = json.loads(history_raw)
        if not isinstance(history, list):
            return []
    except (ValueError, TypeError):
        return []

    models = []
    for entry in history:
        if not isinstance(entry, dict):
            continue
        artifact_path = str(entry.get("artifact_path") or "model").strip()
        flavors = entry.get("flavors") or {}
        primary_flavor = next(iter(flavors), "unknown") if isinstance(flavors, dict) else "unknown"
        models.append({
            "artifact_path": artifact_path,
            "primary_flavor": primary_flavor,
            "run_artifact": True,
        })
    return models


def _extract_dataset_inputs(document: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract dataset_inputs from either the nested or flat shape."""
    # Nested REST shape: document.inputs.dataset_inputs
    inputs_block = document.get("inputs") or {}
    if isinstance(inputs_block, dict):
        raw_datasets = inputs_block.get("dataset_inputs") or []
    else:
        raw_datasets = []

    # Flat shape: document.dataset_inputs
    if not raw_datasets and isinstance(document.get("dataset_inputs"), list):
        raw_datasets = document["dataset_inputs"]

    result = []
    for item in raw_datasets:
        if not isinstance(item, dict):
            continue
        # Nested: {"dataset": {"name": ..., "source": ..., "digest": ...}, "tags": [...]}
        dataset_block = item.get("dataset") or item
        if not isinstance(dataset_block, dict):
            continue
        name = str(dataset_block.get("name") or "").strip()
        source = str(dataset_block.get("source") or "").strip()
        source_type = str(dataset_block.get("source_type") or "").strip()
        digest = str(dataset_block.get("digest") or "").strip()
        profile = dataset_block.get("profile")
        if name or source:
            result.append({
                "name": name or source.rsplit("/", 1)[-1] or "dataset",
                "source": source,
                "source_type": source_type,
                "digest": digest,
                "profile": profile,
            })
    return result


def parse_mlflow_run(
    source: bytes | str | Mapping[str, Any],
    *,
    filename: str = "mlflow_run.json",
) -> MetadataGraphResult:
    """Parse one MLflow run record into training-lineage evidence.

    Returns a ``MetadataGraphResult`` whose payload is a ``kairos.ingest.v1``
    envelope where:
      - Source assets are the ``dataset_inputs`` logged during the run.
      - Target assets are the model artifacts logged to the run.
      - Every edge has ``edge_type = "mlflow_training_input"`` and
        ``evidence_class = "OBSERVED_TRAINING"``.

    If the run has no ``dataset_inputs`` or no model artifacts, the result is
    ok=False with a diagnostic explaining the gap.

    Security / independence: this adapter is pure — it never connects to an
    MLflow tracking server.  The caller supplies the run data.
    """
    document, raw, load_error = _load(source)
    if load_error:
        return MetadataGraphResult(None, (load_error,))
    assert document is not None and raw is not None

    errors: list[Diagnostic] = []
    warnings: list[Diagnostic] = []

    run_id = _extract_run_id(document)
    if not run_id:
        errors.append(Diagnostic("MISSING_RUN_ID",
            "MLflow run must have run_id (info.run_id or top-level run_id)."))
        return MetadataGraphResult(None, tuple(errors))

    status = _extract_status(document)
    is_success = status.upper() in {"FINISHED"}
    is_failed = status.upper() in {"FAILED", "KILLED"}

    evidence_class = (
        "OBSERVED_TRAINING" if is_success
        else "OBSERVED_TRAINING_FAILED" if is_failed
        else "OBSERVED_TRAINING_INCOMPLETE"
    )

    if not is_success:
        warnings.append(Diagnostic(
            "RUN_NOT_FINISHED",
            f"Run {run_id!r} has status {status!r}. "
            "Only FINISHED runs produce OBSERVED_TRAINING edges; "
            "this run will be recorded with status as metadata.",
        ))

    dataset_inputs = _extract_dataset_inputs(document)
    model_artifacts = _extract_model_artifacts(document)

    if not dataset_inputs:
        return MetadataGraphResult(None, (Diagnostic(
            "NO_DATASET_INPUTS",
            f"MLflow run {run_id!r} has no dataset_inputs. "
            "Log datasets with mlflow.log_input() before the run ends.",
        ),))

    if not model_artifacts:
        warnings.append(Diagnostic(
            "NO_MODEL_ARTIFACTS",
            f"MLflow run {run_id!r} has no logged model artifacts "
            "(tags.mlflow.log-model.history is absent or empty). "
            "Dataset→model edges cannot be created without a target model asset. "
            "Dataset assets will still be recorded.",
        ))

    if len(dataset_inputs) > MAX_DATASET_INPUTS:
        return MetadataGraphResult(None, (Diagnostic(
            "TOO_MANY_DATASET_INPUTS",
            f"Run has {len(dataset_inputs)} dataset inputs; "
            f"the limit is {MAX_DATASET_INPUTS} per import.",
        ),))

    # ── Build assets ──────────────────────────────────────────────────────
    assets: list[dict[str, Any]] = []
    dataset_asset_ids: list[str] = []

    for ds in dataset_inputs:
        asset_id = f"mlflow-dataset:{run_id}:{hashlib.sha256(ds['source'].encode() or ds['name'].encode()).hexdigest()[:16]}"
        assets.append({
            "id": asset_id,
            "qualified_name": f"mlflow/dataset/{ds['name']}",
            "name": ds["name"],
            "namespace": f"mlflow/{ds['source_type'] or 'dataset'}",
            "type": "DATASET",
            "kind": "source",
            "metadata": {
                "source": ds["source"],
                "source_type": ds["source_type"],
                "digest": ds["digest"],
                "profile": ds["profile"],
                "mlflow_run_id": run_id,
                "inferred_from": "mlflow_dataset_inputs",
                "never_proves": NEVER_PROVES,
            },
        })
        dataset_asset_ids.append(asset_id)

    model_asset_ids: list[str] = []
    for model in model_artifacts:
        asset_id = f"mlflow-model:{run_id}:{model['artifact_path']}"
        assets.append({
            "id": asset_id,
            "qualified_name": f"mlflow/model/{run_id}/{model['artifact_path']}",
            "name": model["artifact_path"],
            "namespace": f"mlflow/model/{model['primary_flavor']}",
            "type": "MODEL",
            "kind": "output",
            "metadata": {
                "mlflow_run_id": run_id,
                "artifact_path": model["artifact_path"],
                "primary_flavor": model["primary_flavor"],
                "inferred_from": "mlflow_log_model_history",
                "never_proves": NEVER_PROVES,
            },
        })
        model_asset_ids.append(asset_id)

    # ── Build relationships ───────────────────────────────────────────────
    relationships: list[dict[str, Any]] = []
    for src_id in dataset_asset_ids:
        for tgt_id in model_asset_ids:
            relationships.append({
                "source_id": src_id,
                "target_id": tgt_id,
                "edge_type": "mlflow_training_input",
                "evidence_class": evidence_class,
                "provenance": (
                    f"MLflow run {run_id} dataset_inputs — {evidence_class}. "
                    "never_proves: " + NEVER_PROVES
                ),
            })

    if not relationships and model_asset_ids:
        # datasets present, models present — should have edges
        pass  # all combinations already created above

    content_sha256 = hashlib.sha256(raw).hexdigest()

    # ── Extract experiment info for provenance ────────────────────────────
    info_block = document.get("info") or {}
    experiment_id = str(
        (info_block.get("experiment_id") if isinstance(info_block, dict) else None)
        or document.get("experiment_id", "")
    ).strip()

    data_block = document.get("data") or {}
    metrics: dict[str, Any] = {}
    params: dict[str, Any] = {}
    if isinstance(data_block, dict):
        metrics = {k: v for k, v in (data_block.get("metrics") or {}).items()
                   if isinstance(k, str)}
        params = {k: v for k, v in (data_block.get("params") or {}).items()
                  if isinstance(k, str)}
    # Also pick up flat-shape "metrics.*" and "params.*"
    for key, val in document.items():
        if key.startswith("metrics."):
            metrics[key[8:]] = val
        elif key.startswith("params."):
            params[key[7:]] = val

    envelope: dict[str, Any] = {
        "contract_version": CONTRACT_VERSION,
        "source": {
            "kind": "mlflow_run",
            "ref": f"mlflow:{run_id}",
        },
        "assets": assets,
        "relationships": relationships,
        "runs": [],
        "evidence": [],
        "diagnostics": [],
        "provenance": {
            "adapter": "kairos.mlflow",
            "adapter_version": ADAPTER_VERSION,
            "original_filename": filename,
            "content_sha256": content_sha256,
            "mlflow_run_id": run_id,
            "mlflow_status": status,
            "mlflow_experiment_id": experiment_id,
            "metrics_snapshot": metrics,
            "params_snapshot": params,
            "never_proves": NEVER_PROVES,
            "evidence_class": evidence_class,
            "dataset_inputs_count": len(dataset_inputs),
            "model_artifacts_count": len(model_artifacts),
        },
    }

    if not relationships:
        warnings.append(Diagnostic(
            "NO_TRAINING_EDGES",
            "No training edges were created because there are no model artifacts. "
            "Dataset assets are recorded; call mlflow.log_model() to create edges.",
        ))

    return MetadataGraphResult(envelope, (), tuple(warnings))
