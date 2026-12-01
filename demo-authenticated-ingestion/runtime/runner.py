"""Local runner for the real dbt + Airflow demo.

The dashboard is hosted and cannot start Docker, so this small stdlib service
runs on the demo machine. On POST /run it brings the Compose stack up, unpauses
and triggers the Airflow DAG, waits for the run to finish, then returns the
OpenLineage events dbt produced so the browser can ingest them with the
signed-in user's session.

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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
DAG_ID = "enterprise_revenue_dbt_to_kairos"
PORT = int(os.environ.get("KAIROS_RUNNER_PORT", "8792"))
MAX_RUNTIME = int(os.environ.get("KAIROS_RUNNER_TIMEOUT", "900"))

JOBS: dict[str, dict] = {}
LOCK = threading.Lock()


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

        _set(job, step="collecting the OpenLineage events dbt produced")
        sys.path.insert(0, str(ROOT))
        import emit_openlineage  # noqa: E402  (local module next to this file)

        events = emit_openlineage.build_events(ROOT / "dbt_project" / "target", run_id, "")
        _set(job, status="done", step="done", events=events, event_count=len(events),
             finished_at=time.time())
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
