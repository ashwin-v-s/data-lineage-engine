"""
Tests for the MLflow training lineage adapter (B4).

Contracts verified:
  M1  REST-shape run with dataset_inputs + model artifacts → ok, OBSERVED_TRAINING edges.
  M2  Flat-shape run (mlflow.search_runs() dict) also works.
  M3  Every relationship has evidence_class=OBSERVED_TRAINING.
  M4  never_proves sentence present on every relationship and in provenance.
  M5  Missing run_id → MISSING_RUN_ID diagnostic.
  M6  Missing dataset_inputs → NO_DATASET_INPUTS diagnostic.
  M7  Run with no model artifacts → ok but NO_TRAINING_EDGES warning, datasets still created.
  M8  FAILED run → OBSERVED_TRAINING_FAILED evidence_class (not OBSERVED_TRAINING).
  M9  FINISHED run → OBSERVED_TRAINING.
  M10 Provenance carries adapter name, run_id, status, content_sha256, never_proves.
  M11 JSON bytes input works.
  M12 JSON string input works.
  M13 Two calls with identical input produce the same content_sha256 (deterministic).
  M14 Source assets use type=DATASET, target model assets use type=MODEL.
  M15 Metrics and params are captured in provenance (not as separate assets).
  M16 Too many dataset_inputs → TOO_MANY_DATASET_INPUTS diagnostic.
  M17 parse_static_file('mlflow_run', ...) dispatches correctly.
  M18 Non-object root → INVALID_ROOT diagnostic.
  M19 Column-level propagation is NOT emitted (only dataset-level edges).
"""
from __future__ import annotations

import json

import pytest

from ingestion.mlflow_adapter import parse_mlflow_run, NEVER_PROVES
from ingestion.static_files import parse_static_file


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _rest_run(
    run_id: str = "run-abc-123",
    status: str = "FINISHED",
    dataset_name: str = "train_data",
    dataset_source: str = "s3://bucket/train",
    model_path: str = "model",
    flavor: str = "pytorch",
    params: dict | None = None,
    metrics: dict | None = None,
) -> dict:
    """Minimal MLflow REST API shape."""
    history = json.dumps([{"artifact_path": model_path, "flavors": {flavor: {}}}])
    return {
        "info": {
            "run_id": run_id,
            "experiment_id": "exp-1",
            "status": status,
        },
        "data": {
            "params": params or {"lr": "0.01", "epochs": "10"},
            "metrics": metrics or {"accuracy": 0.94, "loss": 0.12},
            "tags": {"mlflow.log-model.history": history},
        },
        "inputs": {
            "dataset_inputs": [
                {
                    "dataset": {
                        "name": dataset_name,
                        "source": dataset_source,
                        "source_type": "S3",
                        "digest": "sha256:abc",
                    },
                    "tags": [],
                }
            ]
        },
    }


def _flat_run(run_id: str = "run-flat-456") -> dict:
    """Flat shape as returned by mlflow.search_runs().to_dict()."""
    history = json.dumps([{"artifact_path": "artifacts/model", "flavors": {"sklearn": {}}}])
    return {
        "run_id": run_id,
        "status": "FINISHED",
        "params.lr": "0.001",
        "metrics.f1": 0.88,
        "tags.mlflow.log-model.history": history,
        "dataset_inputs": [
            {"name": "features", "source": "dbfs:/data/features", "digest": "xyz"}
        ],
    }


# ---------------------------------------------------------------------------
# M1–M4: basic parsing and evidence classification
# ---------------------------------------------------------------------------

class TestBasicParsing:

    def test_m1_rest_shape_produces_training_edges(self):
        r = parse_mlflow_run(_rest_run())
        assert r.ok is True, f"diagnostics: {r.diagnostics}"
        assert len(r.payload["relationships"]) >= 1
        assert len(r.payload["assets"]) >= 2  # at least one dataset + one model

    def test_m2_flat_shape_also_works(self):
        r = parse_mlflow_run(_flat_run())
        assert r.ok is True
        assert len(r.payload["relationships"]) >= 1

    def test_m3_all_relationships_are_observed_training(self):
        r = parse_mlflow_run(_rest_run())
        for rel in r.payload["relationships"]:
            assert rel["evidence_class"] == "OBSERVED_TRAINING", (
                f"expected OBSERVED_TRAINING, got {rel['evidence_class']!r}"
            )
            assert rel["edge_type"] == "mlflow_training_input"

    def test_m4_never_proves_on_every_relationship(self):
        r = parse_mlflow_run(_rest_run())
        for rel in r.payload["relationships"]:
            assert NEVER_PROVES[:30] in rel["provenance"], (
                "never_proves sentence must appear in relationship provenance"
            )
        assert r.payload["provenance"]["never_proves"] == NEVER_PROVES


# ---------------------------------------------------------------------------
# M5–M8: error and edge cases
# ---------------------------------------------------------------------------

class TestErrorCases:

    def test_m5_missing_run_id_returns_diagnostic(self):
        doc = _rest_run()
        doc["info"]["run_id"] = ""
        r = parse_mlflow_run(doc)
        assert r.ok is False
        assert r.diagnostics[0].code == "MISSING_RUN_ID"

    def test_m5_absent_run_id_key(self):
        doc = {"info": {"status": "FINISHED"}, "data": {}, "inputs": {}}
        r = parse_mlflow_run(doc)
        assert r.ok is False
        assert r.diagnostics[0].code == "MISSING_RUN_ID"

    def test_m6_no_dataset_inputs_returns_diagnostic(self):
        doc = _rest_run()
        doc["inputs"]["dataset_inputs"] = []
        r = parse_mlflow_run(doc)
        assert r.ok is False
        assert r.diagnostics[0].code == "NO_DATASET_INPUTS"

    def test_m7_no_model_artifacts_ok_but_warning(self):
        doc = _rest_run()
        doc["data"]["tags"]["mlflow.log-model.history"] = "[]"
        r = parse_mlflow_run(doc)
        assert r.ok is True
        # Datasets still present
        dataset_assets = [a for a in r.payload["assets"] if a["type"] == "DATASET"]
        assert len(dataset_assets) >= 1
        # Warning about no edges
        warning_codes = [w.code for w in r.warnings]
        assert "NO_MODEL_ARTIFACTS" in warning_codes or "NO_TRAINING_EDGES" in warning_codes

    def test_m8_failed_run_uses_observed_training_failed(self):
        r = parse_mlflow_run(_rest_run(status="FAILED"))
        assert r.ok is True
        for rel in r.payload["relationships"]:
            assert rel["evidence_class"] == "OBSERVED_TRAINING_FAILED"
        warning_codes = [w.code for w in r.warnings]
        assert "RUN_NOT_FINISHED" in warning_codes

    def test_m8_killed_run_also_observed_training_failed(self):
        r = parse_mlflow_run(_rest_run(status="KILLED"))
        assert r.ok is True
        for rel in r.payload["relationships"]:
            assert rel["evidence_class"] == "OBSERVED_TRAINING_FAILED"

    def test_m9_finished_run_is_observed_training(self):
        r = parse_mlflow_run(_rest_run(status="FINISHED"))
        for rel in r.payload["relationships"]:
            assert rel["evidence_class"] == "OBSERVED_TRAINING"

    def test_m16_too_many_dataset_inputs(self):
        doc = _rest_run()
        doc["inputs"]["dataset_inputs"] = [
            {"dataset": {"name": f"ds_{i}", "source": f"s3://b/{i}"}}
            for i in range(101)
        ]
        r = parse_mlflow_run(doc)
        assert r.ok is False
        assert r.diagnostics[0].code == "TOO_MANY_DATASET_INPUTS"

    def test_m18_non_object_root(self):
        r = parse_mlflow_run([{"run_id": "x"}])
        assert r.ok is False
        assert r.diagnostics[0].code == "INVALID_ROOT"


# ---------------------------------------------------------------------------
# M10–M13: provenance and determinism
# ---------------------------------------------------------------------------

class TestProvenance:

    def test_m10_provenance_fields_present(self):
        r = parse_mlflow_run(_rest_run(run_id="run-prov"))
        p = r.payload["provenance"]
        assert p["adapter"] == "kairos.mlflow"
        assert p["adapter_version"] == "1.0.0"
        assert p["mlflow_run_id"] == "run-prov"
        assert p["mlflow_status"] == "FINISHED"
        assert len(p["content_sha256"]) == 64
        assert p["never_proves"] == NEVER_PROVES

    def test_m11_bytes_input(self):
        r = parse_mlflow_run(json.dumps(_rest_run()).encode("utf-8"))
        assert r.ok is True

    def test_m12_string_input(self):
        r = parse_mlflow_run(json.dumps(_rest_run()))
        assert r.ok is True

    def test_m13_deterministic_hash(self):
        r1 = parse_mlflow_run(_rest_run())
        r2 = parse_mlflow_run(_rest_run())
        assert r1.payload["provenance"]["content_sha256"] == r2.payload["provenance"]["content_sha256"]

    def test_m15_metrics_and_params_in_provenance(self):
        r = parse_mlflow_run(_rest_run(metrics={"acc": 0.9}, params={"lr": "0.01"}))
        p = r.payload["provenance"]
        assert "acc" in p.get("metrics_snapshot", {})
        assert "lr" in p.get("params_snapshot", {})


# ---------------------------------------------------------------------------
# M14: asset types
# ---------------------------------------------------------------------------

class TestAssetTypes:

    def test_m14_dataset_assets_are_type_dataset(self):
        r = parse_mlflow_run(_rest_run())
        dataset_assets = [a for a in r.payload["assets"] if a["type"] == "DATASET"]
        assert len(dataset_assets) >= 1

    def test_m14_model_assets_are_type_model(self):
        r = parse_mlflow_run(_rest_run())
        model_assets = [a for a in r.payload["assets"] if a["type"] == "MODEL"]
        assert len(model_assets) >= 1

    def test_m19_no_column_level_edges(self):
        """Column-level propagation must NOT be emitted — only dataset-level."""
        r = parse_mlflow_run(_rest_run())
        for rel in r.payload["relationships"]:
            # edge_type must never be a column-level type
            assert "column" not in rel["edge_type"].lower()
        for asset in r.payload["assets"]:
            assert asset.get("type") in {"DATASET", "MODEL"}


# ---------------------------------------------------------------------------
# M17: static_file dispatch
# ---------------------------------------------------------------------------

class TestDispatch:

    def test_m17_parse_static_file_dispatches_mlflow_run(self):
        r = parse_static_file("mlflow_run", _rest_run(), filename="run.json")
        assert r.ok is True
        assert r.payload["provenance"]["adapter"] == "kairos.mlflow"

    def test_unsupported_kind_message_includes_mlflow_run(self):
        r = parse_static_file("unknown_kind", {})
        assert "mlflow_run" in r.diagnostics[0].message
