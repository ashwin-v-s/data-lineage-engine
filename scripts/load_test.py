#!/usr/bin/env python
"""Operator CLI: measure how many concurrent users a Kairos API can serve.

The question this answers is capacity, not correctness: it drives a *running*
API (local or deployed) with a fixed number of simultaneous workers and reports
per-endpoint latency percentiles, throughput and error rates. Run a ladder of
concurrency levels and the point where p95 latency or 5xx errors collapse is the
project's practical ceiling for the data you have loaded.

The default scenario is read-only (``/catalog``, ``/assets/{id}/lineage`` and
``/health``) so it never writes to the database. Pass ``--scenario catalog`` or
``--scenario lineage`` to isolate one endpoint.

Authentication: pass ``--token`` or set ``KAIROS_TEST_USER_TOKEN``. When no
token is available the script performs the same Supabase password grant as
``scripts/get_test_token.py`` using ``SUPABASE_URL``,
``SUPABASE_PUBLISHABLE_KEY``, ``KAIROS_TEST_USER_EMAIL`` and
``KAIROS_TEST_USER_PASSWORD``. Secrets are read from the environment or the
git-ignored ``.env`` and are never printed.

Usage
-----
    # warm single stage: 20 simultaneous users for 30 seconds
    python scripts/load_test.py --base-url http://127.0.0.1:8000/api/v1 --users 20

    # capacity ladder against the deployment (the useful run)
    python scripts/load_test.py --base-url https://<deployment>/api/v1 \
        --ramp 1,5,10,25,50 --duration 30

    # only the heavy catalog snapshot
    python scripts/load_test.py --scenario catalog --ramp 5,10,20

The script exits non-zero when any stage exceeds ``--max-error-rate`` (default
1%), so a CI job or a person can gate on it.
"""
from __future__ import annotations

import argparse
import math
import os
import random
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

import httpx

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

load_dotenv = None
try:
    from dotenv import load_dotenv  # type: ignore[no-redef]
except ImportError:  # dotenv is optional for this operator script
    pass

if load_dotenv is not None:
    load_dotenv(ROOT_DIR / ".env", override=False)


DEFAULT_BASE_URL = "http://127.0.0.1:8000/api/v1"
CATALOG_PATH = "/catalog?limit=100"
HEALTH_PATH = "/health"


@dataclass
class Sample:
    endpoint: str
    status: int
    seconds: float
    detail: str = ""


@dataclass
class StageResult:
    users: int
    duration: float
    samples: list[Sample] = field(default_factory=list)

    @property
    def requests(self) -> int:
        return len(self.samples)

    @property
    def errors(self) -> int:
        return sum(1 for s in self.samples if s.status >= 500 or s.status == 0)

    @property
    def error_rate(self) -> float:
        return self.errors / self.requests if self.requests else 0.0

    @property
    def throughput(self) -> float:
        return self.requests / self.duration if self.duration else 0.0


def percentile(values: Sequence[float], fraction: float) -> float:
    """Linear-interpolated percentile without a numpy dependency."""
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] * (upper - position) + ordered[upper] * (position - lower)


def discover_asset_id(base_url: str, headers: dict[str, str], timeout: float) -> str | None:
    """Return one asset id from the catalog so lineage can be exercised."""
    try:
        response = httpx.get(f"{base_url}{CATALOG_PATH}", headers=headers, timeout=timeout)
        response.raise_for_status()
        assets = response.json().get("assets") or []
        return str(assets[0]["id"]) if assets else None
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return None


def resolve_token(args: argparse.Namespace) -> str | None:
    token = (args.token or os.getenv("KAIROS_TEST_USER_TOKEN") or "").strip()
    if token:
        return token

    supabase_url = (os.getenv("SUPABASE_URL") or "").rstrip("/")
    anon_key = (os.getenv("SUPABASE_PUBLISHABLE_KEY") or "").strip()
    email = (os.getenv("KAIROS_TEST_USER_EMAIL") or "").strip()
    password = (os.getenv("KAIROS_TEST_USER_PASSWORD") or "").strip()
    if not (supabase_url and anon_key and email and password):
        return None

    try:
        response = httpx.post(
            f"{supabase_url}/auth/v1/token?grant_type=password",
            headers={"apikey": anon_key, "Content-Type": "application/json"},
            json={"email": email, "password": password},
            timeout=15,
        )
        response.raise_for_status()
        return str(response.json().get("access_token") or "") or None
    except (httpx.HTTPError, ValueError):
        return None


def build_endpoints(
    scenario: str, base_url: str, headers: dict[str, str], timeout: float
) -> list[tuple[str, str, int]]:
    """Return ``(name, url, weight)`` triples for the chosen scenario."""
    catalog = f"{base_url}{CATALOG_PATH}"
    health = f"{base_url}{HEALTH_PATH}"
    if scenario == "catalog":
        return [("catalog", catalog, 1)]
    if scenario == "health":
        return [("health", health, 1)]

    asset_id = discover_asset_id(base_url, headers, timeout)
    lineage = f"{base_url}/assets/{asset_id}/lineage" if asset_id else health
    lineage_name = "lineage" if asset_id else "health"
    if scenario == "lineage":
        return [(lineage_name, lineage, 1)]
    # mixed: catalog and lineage dominate, health is the cheap control probe
    return [("catalog", catalog, 4), (lineage_name, lineage, 3), ("health", health, 1)]


def choose(endpoints: list[tuple[str, str, int]], rng: random.Random) -> tuple[str, str]:
    total = sum(weight for _, _, weight in endpoints)
    pick = rng.uniform(0, total)
    upto = 0.0
    for name, url, weight in endpoints:
        upto += weight
        if pick <= upto:
            return name, url
    name, url, _ = endpoints[-1]
    return name, url


def run_stage(
    users: int,
    duration: float,
    endpoints: list[tuple[str, str, int]],
    headers: dict[str, str],
    timeout: float,
    think_time: float,
) -> StageResult:
    """Drive ``users`` simultaneous workers for ``duration`` seconds."""
    result = StageResult(users=users, duration=duration)
    lock = threading.Lock()
    stop_at = time.perf_counter() + duration

    def worker(seed: int) -> None:
        rng = random.Random(seed)
        local: list[Sample] = []
        with httpx.Client(headers=headers, timeout=timeout, follow_redirects=False) as client:
            while time.perf_counter() < stop_at:
                name, url = choose(endpoints, rng)
                started = time.perf_counter()
                try:
                    response = client.get(url)
                    elapsed = time.perf_counter() - started
                    detail = "" if response.status_code < 400 else response.text[:160]
                    local.append(Sample(name, response.status_code, elapsed, detail))
                except httpx.HTTPError as exc:
                    local.append(Sample(name, 0, time.perf_counter() - started, str(exc)[:160]))
                if think_time > 0:
                    time.sleep(rng.uniform(0, think_time))
        with lock:
            result.samples.extend(local)

    threads = [
        threading.Thread(target=worker, args=(index,), daemon=True)
        for index in range(max(1, users))
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    return result


def report(stage: StageResult) -> None:
    print(f"\nStage: {stage.users} simultaneous users for {stage.duration:.0f}s")
    header = (
        f"{'endpoint':<10}{'req':>7}{'rps':>8}{'p50ms':>9}{'p95ms':>9}{'p99ms':>9}"
        f"{'2xx':>7}{'4xx':>7}{'5xx':>7}"
    )
    print(header)
    print("-" * len(header))

    names = sorted({sample.endpoint for sample in stage.samples})
    for name in names:
        rows = [s for s in stage.samples if s.endpoint == name]
        latencies = [s.seconds * 1000 for s in rows if s.status != 0]
        ok = sum(1 for s in rows if 200 <= s.status < 300)
        client_errors = sum(1 for s in rows if 400 <= s.status < 500)
        server_errors = sum(1 for s in rows if s.status >= 500 or s.status == 0)
        print(
            f"{name:<10}{len(rows):>7}{len(rows) / stage.duration:>8.1f}"
            f"{percentile(latencies, 0.50):>9.0f}{percentile(latencies, 0.95):>9.0f}"
            f"{percentile(latencies, 0.99):>9.0f}{ok:>7}{client_errors:>7}{server_errors:>7}"
        )

    all_latency = [s.seconds * 1000 for s in stage.samples if s.status != 0]
    print(
        f"{'TOTAL':<10}{stage.requests:>7}{stage.throughput:>8.1f}"
        f"{percentile(all_latency, 0.50):>9.0f}{percentile(all_latency, 0.95):>9.0f}"
        f"{percentile(all_latency, 0.99):>9.0f}"
        f"{sum(1 for s in stage.samples if 200 <= s.status < 300):>7}"
        f"{sum(1 for s in stage.samples if 400 <= s.status < 500):>7}"
        f"{stage.errors:>7}"
    )

    failures = [s for s in stage.samples if s.status >= 400 or s.status == 0]
    if failures:
        seen: set[tuple[int, str]] = set()
        print("\n  First failures:")
        for sample in failures:
            key = (sample.status, sample.detail)
            if key in seen:
                continue
            seen.add(key)
            label = "TIMEOUT/NETWORK" if sample.status == 0 else str(sample.status)
            print(f"    {label}: {sample.detail or '(empty body)'}")
            if len(seen) >= 5:
                break

    if stage.error_rate > 0:
        print(f"\n  Server error rate: {stage.error_rate:.2%}")
    if any("pool exhausted" in s.detail.lower() for s in stage.samples):
        print("  ! Database pool exhaustion observed — this is the per-instance ceiling.")


def parse_ramp(raw: str | None, users: int) -> list[int]:
    if not raw:
        return [users]
    levels: list[int] = []
    for piece in raw.split(","):
        piece = piece.strip()
        if piece:
            levels.append(int(piece))
    return levels or [users]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--base-url",
        default=os.getenv("KAIROS_LOAD_BASE_URL", DEFAULT_BASE_URL),
        help=f"API base that serves /catalog (default: {DEFAULT_BASE_URL})",
    )
    parser.add_argument("--token", default=None, help="Supabase access token or Kairos API key")
    parser.add_argument("--users", type=int, default=20, help="simultaneous users for a single stage")
    parser.add_argument(
        "--ramp",
        default=None,
        help="comma-separated concurrency ladder, e.g. 1,5,10,25,50 (overrides --users)",
    )
    parser.add_argument("--duration", type=float, default=30.0, help="seconds per stage")
    parser.add_argument(
        "--scenario",
        choices=("mixed", "catalog", "lineage", "health"),
        default="mixed",
        help="which endpoints to drive",
    )
    parser.add_argument("--think-time", type=float, default=0.2, help="max random pause between requests")
    parser.add_argument("--timeout", type=float, default=30.0, help="per-request timeout in seconds")
    parser.add_argument(
        "--max-error-rate",
        type=float,
        default=0.01,
        help="fail the run when a stage exceeds this 5xx rate (default 0.01)",
    )
    args = parser.parse_args(argv)

    base_url = args.base_url.rstrip("/")
    token = resolve_token(args)
    if not token:
        print(
            "ERROR: no credentials. Pass --token, or set KAIROS_TEST_USER_TOKEN, or set "
            "SUPABASE_URL + SUPABASE_PUBLISHABLE_KEY + KAIROS_TEST_USER_EMAIL + "
            "KAIROS_TEST_USER_PASSWORD in .env.",
            file=sys.stderr,
        )
        return 2

    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    try:
        health = httpx.get(f"{base_url}{HEALTH_PATH}", headers=headers, timeout=args.timeout)
        health.raise_for_status()
    except httpx.HTTPError as exc:
        print(f"ERROR: {base_url} is not answering: {exc}", file=sys.stderr)
        return 2

    print(f"Target      : {base_url}")
    print(f"Scenario    : {args.scenario}")
    print(f"Think time  : 0-{args.think_time:.2f}s")
    print("Read-only   : no write endpoints are called")

    endpoints = build_endpoints(args.scenario, base_url, headers, args.timeout)
    if endpoints[0][0] == "health" and args.scenario in ("catalog", "lineage"):
        print("WARNING: the requested endpoint could not be resolved; falling back to /health")

    exit_code = 0
    for level in parse_ramp(args.ramp, args.users):
        stage = run_stage(
            users=level,
            duration=args.duration,
            endpoints=endpoints,
            headers=headers,
            timeout=args.timeout,
            think_time=args.think_time,
        )
        report(stage)
        if stage.error_rate > args.max_error_rate:
            exit_code = 1
        if stage.requests and percentile([s.seconds for s in stage.samples], 0.95) > args.timeout * 0.8:
            exit_code = 1

    print("\nInterpretation: the highest stage that stays under "
          f"{args.max_error_rate:.0%} errors and {args.timeout * 0.8:.0f}s p95 is the "
          "practical ceiling for the data currently loaded.")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
