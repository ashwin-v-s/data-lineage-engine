"""Contract checks for dbt-artifact-derived OpenLineage demo events."""

from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path


EMITTER_PATH = (
    Path(__file__).resolve().parents[1]
    / "demo-authenticated-ingestion"
    / "runtime"
    / "emit_openlineage.py"
)
spec = importlib.util.spec_from_file_location("kairos_demo_emitter", EMITTER_PATH)
assert spec and spec.loader
emitter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(emitter)


def test_successful_dbt_artifact_produces_standard_run_and_dataset_events(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "manifest.json").write_text(
        '{"metadata":{"project_name":"revenue_demo","generated_at":"2026-12-01T10:00:00Z"},'
        '"nodes":{"model.revenue_demo.daily_revenue":{"name":"daily_revenue",'
        '"resource_type":"model","database":"revenue_demo","schema":"analytics",'
        '"alias":"daily_revenue","depends_on":{"nodes":["source.revenue_demo.raw.orders"]}}},'
        '"sources":{"source.revenue_demo.raw.orders":{"name":"orders","resource_type":"source",'
        '"database":"revenue_demo","schema":"raw_enterprise","identifier":"orders_feed"}}}',
        encoding="utf-8",
    )
    (target / "run_results.json").write_text(
        '{"metadata":{"invocation_id":"dbt-invocation-1","generated_at":"2026-12-01T10:00:00Z"},'
        '"results":[{"unique_id":"model.revenue_demo.daily_revenue","resource_type":"model",'
        '"status":"success","execution_time":1.25,"timing":[{"started_at":"2026-12-01T09:59:59Z",'
        '"completed_at":"2026-12-01T10:00:00Z"}]}]}',
        encoding="utf-8",
    )

    events = emitter.build_events(target, "airflow-run-1", "2026-12-01T09:59:00Z")

    assert events[0]["eventType"] == "START"
    assert events[-1]["eventType"] == "COMPLETE"
    node_complete = next(e for e in events if e["job"]["name"] == "dbt.revenue_demo.daily_revenue" and e["eventType"] == "COMPLETE")
    assert node_complete["run"]["runId"] == str(uuid.uuid5(uuid.NAMESPACE_URL, "dbt-invocation-1:model.revenue_demo.daily_revenue"))
    assert node_complete["inputs"] == [{"namespace": "postgres://warehouse/revenue_demo", "name": "raw_enterprise.orders_feed"}]
    assert node_complete["outputs"] == [{"namespace": "postgres://warehouse/revenue_demo", "name": "analytics.daily_revenue"}]


def test_failed_dbt_result_emits_failed_run_without_runtime_lineage(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "manifest.json").write_text(
        '{"metadata":{"project_name":"revenue_demo"},"nodes":{"model.revenue_demo.bad":'
        '{"name":"bad","resource_type":"model","depends_on":{"nodes":[]}}},"sources":{}}',
        encoding="utf-8",
    )
    (target / "run_results.json").write_text(
        '{"metadata":{"invocation_id":"dbt-failed-1"},"results":[{"unique_id":"model.revenue_demo.bad",'
        '"resource_type":"model","status":"error"}]}',
        encoding="utf-8",
    )

    events = emitter.build_events(target, "airflow-run-failed", "2026-12-01T09:59:00Z")

    assert any(e["eventType"] == "FAIL" for e in events)
    assert not any(e["eventType"] == "COMPLETE" and e["outputs"] for e in events)
