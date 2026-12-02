"""Local runner for the real dbt + Airflow demo.

The dashboard is hosted and cannot start Docker, so this small stdlib service
runs on the demo machine. On POST /run it brings the Compose stack up, unpauses
and triggers the Airflow DAG, then exposes the generated dbt manifest and
run-results artifacts for authenticated browser import. The Airflow publisher
sends OpenLineage directly to Kairos with its HMAC key.

Run:  python runner.py
Then open the dashboard and press "Run demo (dbt + Airflow)".
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
DAG_ID = "enterprise_revenue_dbt_to_kairos"
PORT = int(os.environ.get("KAIROS_RUNNER_PORT", "8792"))
MAX_RUNTIME = int(os.environ.get("KAIROS_RUNNER_TIMEOUT", "900"))

JOBS: dict[str, dict] = {}
LOCK = threading.Lock()

# Artifacts dbt build writes into dbt_project/target/. Served read-only to the
# dashboard so the operator can open the manifest the run actually produced.
ARTIFACTS = (
    "manifest.json",
    "run_results.json",
    "graph_summary.json",
    "semantic_manifest.json",
    "catalog.json",
)
TARGET_DIR = ROOT / "dbt_project" / "target"


def _docker() -> list[str]:
    override = os.environ.get("KAIROS_DOCKER_CMD", "").strip()
    if override:
        return override.split()
    if shutil.which("docker"):
        return ["docker"]
    # Docker Engine installed inside WSL (no Docker Desktop on the host).
    return ["wsl", "-d", os.environ.get("KAIROS_WSL_DISTRO", "Ubuntu"), "-u", "root", "--", "docker"]


def _path(path: Path) -> str:
    text = str(path)
    if _docker()[0] != "wsl":
        return text
    drive, rest = os.path.splitdrive(text)
    if not drive:
        return text.replace("\\", "/")
    return "/mnt/" + drive[0].lower() + rest.replace("\\", "/")


def _run(cmd: list[str], timeout: int) -> str:
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-8:]
        raise RuntimeError(f"{' '.join(cmd[:4])} exited {proc.returncode}: " + " | ".join(tail))
    return proc.stdout.strip()


def _compose(*args: str, timeout: int = 300) -> str:
    return _run(
        [
            *_docker(), "compose",
            "-f", _path(ROOT / "docker-compose.yml"),
            "--env-file", _path(ROOT / ".env"),
            *args,
        ],
        timeout,
    )


def _human_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _artifact_list() -> list[dict]:
    files = []
    for name in ARTIFACTS:
        path = TARGET_DIR / name
        if not path.is_file():
            continue
        stat = path.stat()
        files.append({
            "name": name,
            "path": str(path),
            "size": stat.st_size,
            "size_human": _human_size(stat.st_size),
            "modified_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(stat.st_mtime)),
        })
    return files


def _summarize(events: list[dict]) -> dict:
    """Describe what the finished dbt run produced, from its own artifacts."""
    summary: dict = {
        "target_dir": str(TARGET_DIR),
        "invocation_id": None,
        "dbt_version": None,
        "generated_at": None,
        "elapsed_seconds": None,
        "models": [],
        "tests": {"pass": 0, "warn": 0, "error": 0, "skipped": 0},
        "events": len(events),
        "start_events": sum(1 for e in events if e.get("eventType") == "START"),
        "complete_events": sum(1 for e in events if e.get("eventType") == "COMPLETE"),
        "artifacts": _artifact_list(),
    }
    results_path = TARGET_DIR / "run_results.json"
    manifest_path = TARGET_DIR / "manifest.json"
    if not results_path.is_file():
        return summary
    results_doc = json.loads(results_path.read_text(encoding="utf-8"))
    metadata = results_doc.get("metadata") or {}
    summary["invocation_id"] = metadata.get("invocation_id")
    summary["dbt_version"] = metadata.get("dbt_version")
    summary["generated_at"] = metadata.get("generated_at")
    summary["elapsed_seconds"] = round(float(results_doc.get("elapsed_time") or 0), 2)

    manifest_nodes: dict = {}
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest_nodes = manifest.get("nodes") or {}

    for result in results_doc.get("results") or []:
        if not isinstance(result, dict):
            continue
        unique_id = str(result.get("unique_id") or "")
        node = manifest_nodes.get(unique_id) or {}
        resource_type = str(result.get("resource_type") or node.get("resource_type") or "").lower()
        status = str(result.get("status") or "").lower()
        if resource_type == "test":
            if status in {"pass", "success"}:
                summary["tests"]["pass"] += 1
            elif status == "warn":
                summary["tests"]["warn"] += 1
            elif status in {"error", "fail", "runtime error"}:
                summary["tests"]["error"] += 1
            elif status in {"skipped", "skip"}:
                summary["tests"]["skipped"] += 1
            continue
        if resource_type not in {"model", "seed", "snapshot"}:
            continue
        response = result.get("adapter_response") or {}
        rows = response.get("rows_affected") if isinstance(response, dict) else None
        summary["models"].append({
            "name": str(node.get("name") or unique_id.rsplit(".", 1)[-1]),
            "relation": result.get("relation_name") or node.get("relation_name"),
            "materialized": node.get("config", {}).get("materialized") if isinstance(node.get("config"), dict) else None,
            "rows": rows,
            "status": status or "unknown",
        })
    return summary


def _set(job: dict, **values) -> None:
    with LOCK:
        job.update(values)
        job["updated_at"] = time.time()


def _run_job(job: dict) -> None:
    try:
        _set(job, step="starting the PostgreSQL + Airflow stack")
        _compose("up", "-d", "--wait", timeout=420)

        _set(job, step="unpausing the Airflow DAG")
        for attempt in range(30):
            try:
                _compose("exec", "-T", "airflow-scheduler", "airflow", "dags", "unpause", DAG_ID, timeout=120)
                break
            except Exception:
                if attempt == 29:
                    raise
                time.sleep(5)

        _set(job, step="triggering the dbt build through Airflow")
        triggered_at = time.time()
        run_id = "kairos_demo_" + time.strftime("%Y%m%dT%H%M%S", time.gmtime()) + "_" + uuid.uuid4().hex[:6]
        _compose(
            "exec", "-T", "airflow-scheduler", "airflow",
            "dags", "trigger", "-r", run_id, DAG_ID, timeout=180,
        )
        _set(job, step="running dbt build", run_id=run_id)

        deadline = time.time() + MAX_RUNTIME
        state = ""
        while time.time() < deadline:
            time.sleep(5)
            try:
                state = _compose(
                    "exec", "-T", "airflow-db", "psql", "-U", "airflow", "-d", "airflow", "-tAc",
                    f"select state from dag_run where dag_id = '{DAG_ID}' and run_id = '{run_id}'",
                    timeout=60,
                ).strip().splitlines()[-1].strip()
            except Exception:
                continue
            if state in {"success", "failed"}:
                break
            _set(job, step=f"running dbt build ({state or 'queued'})")
        if state != "success":
            raise RuntimeError(f"Airflow DAG finished with state '{state or 'unknown'}'")

        # A successful leaf task must not hide a failed upstream dbt task.
        # Verify the critical task states independently before exposing artifacts.
        task_states = _compose(
            "exec", "-T", "airflow-db", "psql", "-U", "airflow", "-d", "airflow", "-tAc",
            "select task_id || '=' || state from task_instance "
            f"where dag_id = '{DAG_ID}' and run_id = '{run_id}' "
            "and task_id in ('ingest_new_demo_batch','dbt_build','publish_openlineage_to_kairos') "
            "order by task_id",
            timeout=60,
        )
        expected = {
            "ingest_new_demo_batch=success",
            "dbt_build=success",
            "publish_openlineage_to_kairos=success",
        }
        actual = set(task_states.splitlines())
        if actual != expected:
            raise RuntimeError("Airflow did not complete every pipeline task successfully: " + ", ".join(sorted(actual)))

        _set(job, step="collecting the OpenLineage events dbt produced")
        sys.path.insert(0, str(ROOT))
        import emit_openlineage  # noqa: E402  (local module next to this file)

        events = emit_openlineage.build_events(TARGET_DIR, run_id, "")
        summary = _summarize(events)
        generated_at = summary.get("generated_at")
        if not isinstance(generated_at, str) or not generated_at.strip():
            raise RuntimeError("The current dbt run did not produce a generated_at timestamp in run_results.json")
        try:
            generated_epoch = datetime.fromisoformat(generated_at.replace("Z", "+00:00")).timestamp()
        except ValueError as exc:
            raise RuntimeError("dbt run_results.json contains an invalid generated_at timestamp") from exc
        if generated_epoch < triggered_at - 30:
            raise RuntimeError("The dbt artifacts are older than this Airflow run; refusing to import stale artifacts")
        successful_models = {
            model["name"] for model in summary["models"]
            if model.get("status") == "success"
        }
        if "fct_demo_run_revenue" not in successful_models:
            raise RuntimeError("The current dbt run did not successfully build fct_demo_run_revenue")
        _set(job, status="done", step="done", event_count=len(events),
             summary=summary, finished_at=time.time())
    except Exception as exc:
        traceback.print_exc()
        _set(job, status="failed", step="failed", error=str(exc), finished_at=time.time())


class Handler(BaseHTTPRequestHandler):
    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "content-type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Cache-Control", "no-store")

    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            return self._send(200, {"ok": True, "root": str(ROOT), "dag": DAG_ID, "docker": _docker()})
        if parsed.path == "/artifact":
            name = (parse_qs(parsed.query).get("name") or [""])[0]
            path = TARGET_DIR / name
            if name not in ARTIFACTS or not path.is_file():
                return self._send(404, {"error": "unknown artifact"})
            data = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self._cors()
            self.end_headers()
            self.wfile.write(data)
            return
        if parsed.path == "/status":
            job_id = (parse_qs(parsed.query).get("job_id") or [""])[0]
            with LOCK:
                job = dict(JOBS[job_id]) if job_id in JOBS else None
            if job is None:
                return self._send(404, {"error": "unknown job"})
            return self._send(200, job)
        return self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if urlparse(self.path).path != "/run":
            return self._send(404, {"error": "not found"})
        job_id = uuid.uuid4().hex
        job = {"job_id": job_id, "status": "running", "step": "queued", "started_at": time.time()}
        with LOCK:
            JOBS[job_id] = job
        threading.Thread(target=_run_job, args=(job,), daemon=True).start()
        return self._send(202, {"job_id": job_id})

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("runner: " + (fmt % args) + "\n")


def main() -> None:
    print(f"Kairos demo runner on http://127.0.0.1:{PORT} (root {ROOT})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
