"""Turn dbt's generated artifacts into signed OpenLineage events for Kairos.

This adapter reports only resources present in dbt's run_results.json. It uses
manifest dependencies to name inputs and never emits column-level lineage.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def iso(value: object, fallback: str) -> str:
    return value if isinstance(value, str) and value.strip() else fallback


def qualified_dataset(resource: dict, fallback_name: str) -> dict[str, str]:
    database = resource.get("database") or "revenue_demo"
    schema = resource.get("schema") or "analytics"
    name = resource.get("alias") or resource.get("identifier") or resource.get("name") or fallback_name
    return {
        "namespace": f"postgres://warehouse/{database}",
        "name": f"{schema}.{name}",
    }


def make_event(event_type: str, run_id: str, job_name: str, event_time: str,
               inputs: list[dict], outputs: list[dict], facets: dict | None = None,
               job_facets: dict | None = None) -> dict:
    payload = {
        "eventType": event_type,
        "eventTime": event_time,
        "producer": "https://github.com/Jat-in32006/data-lineage-engine",
        "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent",
        "run": {"runId": run_id, "facets": facets or {}},
        "job": {"namespace": "kairos-demo", "name": job_name, "facets": job_facets or {}},
        "inputs": inputs,
        "outputs": outputs,
    }
    payload["eventId"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return payload


def post_events(endpoint: str, secret: str, events: list[dict]) -> list[dict]:
    outcomes = []
    for offset in range(0, len(events), 100):
        batch = events[offset:offset + 100]
        body = json.dumps({"events": batch}, separators=(",", ":")).encode("utf-8")
        signature = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        request = Request(
            endpoint,
            data=body,
            headers={
                "Content-Type": "application/json",
                "X-Kairos-Signature": f"sha256={signature}",
                "User-Agent": "kairos-dbt-demo/1.0",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=120) as response:
                outcomes.append(json.loads(response.read().decode("utf-8")))
        except HTTPError as exc:
            detail = exc.read(2048).decode("utf-8", errors="replace")
            raise RuntimeError(f"Kairos rejected OpenLineage events (HTTP {exc.code}): {detail}") from exc
        except URLError as exc:
            raise RuntimeError(f"Could not reach Kairos OpenLineage endpoint: {exc.reason}") from exc
    return outcomes


def build_events(target_dir: Path, airflow_run_id: str, logical_date: str) -> list[dict]:
    manifest_path = target_dir / "manifest.json"
    results_path = target_dir / "run_results.json"
    if not manifest_path.is_file():
        raise RuntimeError(f"dbt did not produce {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc).isoformat()
    generated = iso(manifest.get("metadata", {}).get("generated_at"), now)
    invocation_id = "unknown"
    results: list[dict] = []
    if results_path.is_file():
        result_doc = json.loads(results_path.read_text(encoding="utf-8"))
        invocation_id = str(result_doc.get("metadata", {}).get("invocation_id") or "unknown")
        generated = iso(result_doc.get("metadata", {}).get("generated_at"), generated)
        results = [item for item in result_doc.get("results", []) if isinstance(item, dict)]

    resources: dict[str, dict] = {}
    for group in ("nodes", "sources", "exposures"):
        for key, value in manifest.get(group, {}).items():
            if isinstance(value, dict):
                resources[key] = value

    failed = any(str(r.get("status", "")).lower() in {"error", "fail", "runtime error"} for r in results)
    parent_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"kairos-demo:{airflow_run_id or invocation_id}"))
    project_name = str(manifest.get("metadata", {}).get("project_name") or "enterprise_revenue_demo")
    dbt_run_facet = {
        "_schemaURL": "https://openlineage.io/spec/facets/1-0-0/dbt-run-run-facet.json",
        "invocation_id": invocation_id,
        "project_name": project_name,
        "profile_name": "demo",
        "full_refresh": False,
    }
    parent_facet = {
        "_schemaURL": "https://openlineage.io/spec/facets/1-0-0/ParentRunFacet.json",
        "run": {"runId": parent_id},
        "job": {"namespace": "kairos-demo", "name": f"airflow.{project_name}"},
    }
    events = [make_event(
        "START", parent_id, f"airflow.{project_name}", logical_date or generated, [], [],
        {"dbt_run": dbt_run_facet},
    )]

    for result in results:
        unique_id = str(result.get("unique_id") or "")
        resource = resources.get(unique_id)
        if not unique_id or not resource:
            continue
        resource_type = str(result.get("resource_type") or resource.get("resource_type") or "").lower()
        if resource_type not in {"model", "seed", "snapshot", "test"}:
            continue
        status = str(result.get("status") or "").lower()
        if status in {"skip", "skipped", "partial success"}:
            continue
        run_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{invocation_id}:{unique_id}"))
        name = str(resource.get("name") or unique_id.rsplit(".", 1)[-1])
        job_name = f"dbt.{project_name}.{name}"
        depends_on = resource.get("depends_on", {}).get("nodes", [])
        inputs = [
            qualified_dataset(resources[parent], parent.rsplit(".", 1)[-1])
            for parent in depends_on
            if parent in resources and resources[parent].get("resource_type") in {"model", "seed", "snapshot", "source"}
        ]
        outputs = [qualified_dataset(resource, name)] if resource_type in {"model", "seed", "snapshot"} else []
        timing = result.get("timing") if isinstance(result.get("timing"), list) else []
        started = next((t.get("started_at") for t in timing if isinstance(t, dict) and t.get("started_at")), generated)
        completed = next((t.get("completed_at") for t in reversed(timing) if isinstance(t, dict) and t.get("completed_at")), generated)
        facets = {"dbt_run": dbt_run_facet, "parent": parent_facet}
        job_facets = {
            "dbt_node_metadata": {
                "_schemaURL": "https://openlineage.io/spec/facets/1-0-0/dbt-node-job-facet.json",
                "unique_id": unique_id,
                "resource_type": resource_type,
                "original_file_path": resource.get("original_file_path"),
                "tags": resource.get("tags", []),
            }
        }
        events.append(make_event("START", run_id, job_name, str(started), [], [], facets, job_facets))
        if status in {"error", "fail", "runtime error"}:
            events.append(make_event("FAIL", run_id, job_name, str(completed), [], [], facets, job_facets))
        elif status in {"success", "pass", "warn"}:
            events.append(make_event("COMPLETE", run_id, job_name, str(completed), inputs, outputs, facets, job_facets))

    events.append(make_event(
        "FAIL" if failed else "COMPLETE", parent_id, f"airflow.{project_name}", now, [], [],
        {"dbt_run": dbt_run_facet},
    ))
    return events


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target-dir", type=Path, required=True)
    parser.add_argument("--airflow-run-id", default="")
    parser.add_argument("--airflow-logical-date", default="")
    args = parser.parse_args()
    endpoint = os.environ.get("KAIROS_OPENLINEAGE_ENDPOINT", "").strip()
    secret = os.environ.get("KAIROS_WEBHOOK_SIGNING_SECRET", "").strip()
    if not endpoint.startswith("https://"):
        raise RuntimeError("KAIROS_OPENLINEAGE_ENDPOINT must be a configured HTTPS URL")
    if len(secret) < 32:
        raise RuntimeError("KAIROS_WEBHOOK_SIGNING_SECRET must contain at least 32 characters")
    events = build_events(args.target_dir, args.airflow_run_id, args.airflow_logical_date)
    outcomes = post_events(endpoint, secret, events)
    accepted = sum(int(item.get("accepted", 0)) for item in outcomes)
    print(json.dumps({"sent": len(events), "accepted": accepted, "batches": outcomes}, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"OpenLineage delivery failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
