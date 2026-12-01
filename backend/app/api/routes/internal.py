"""Server-to-server scheduler triggers.

These routes intentionally sit outside the user-authenticated routers. They
require a dedicated machine credential and fail closed when none is configured.

Two independent machine callers are supported, and either one may be present:

* ``Authorization: Bearer <KAIROS_SCHEDULER_TOKEN>`` — the GitHub Actions
  scheduled workflow (see ``.github/workflows/freshness-sweep.yml``).
* ``X-Kairos-Cron-Secret: <KAIROS_CRON_SECRET>`` — the in-database Supabase
  ``pg_cron`` + ``pg_net`` job installed by
  ``scripts/db/configure_freshness_cron.py``.

The route accepts no workspace argument. The runner discovers due targets
server-side and re-enters each workspace through ``set_workspace_id`` before
evaluating, so a caller can never choose which workspace is evaluated.
"""
from __future__ import annotations

import os
import secrets

from fastapi import APIRouter, Header, HTTPException

from backend.app.services.freshness_runner import run_scheduled_freshness

router = APIRouter(prefix="/internal", tags=["internal"])

_CRON_SECRET_ENV = "KAIROS_CRON_SECRET"
_SCHEDULER_TOKEN_ENV = "KAIROS_SCHEDULER_TOKEN"


def _bearer_token(authorization: str | None) -> str | None:
    """Return the bearer value from an Authorization header, or None."""
    if not authorization:
        return None
    scheme, _, value = authorization.partition(" ")
    if scheme.strip().lower() != "bearer":
        return None
    return value.strip() or None


def _matches(provided: str | None, env_name: str) -> bool:
    """Constant-time compare against a configured secret.

    A missing/empty configuration never matches, so an unset variable can
    never be satisfied by an empty header.
    """
    configured = os.getenv(env_name, "").strip()
    if not configured or not provided:
        return False
    return secrets.compare_digest(provided, configured)


@router.post("/freshness/run")
def run_freshness_schedule(
    authorization: str | None = Header(default=None),
    x_kairos_cron_secret: str | None = Header(default=None),
):
    """Run due scheduled freshness evaluations.

    The caller is a scheduler, not a browser. Missing credentials are a 503
    (route disabled) while a wrong credential is a 401, so an unconfigured
    deployment is never silently public.
    """
    cron_configured = bool(os.getenv(_CRON_SECRET_ENV, "").strip())
    token_configured = bool(os.getenv(_SCHEDULER_TOKEN_ENV, "").strip())
    if not cron_configured and not token_configured:
        raise HTTPException(
            status_code=503,
            detail="Scheduled freshness is not configured on this deployment.",
        )

    token = _bearer_token(authorization)
    if not _matches(token, _SCHEDULER_TOKEN_ENV) and not _matches(
        x_kairos_cron_secret, _CRON_SECRET_ENV
    ):
        raise HTTPException(status_code=401, detail="Scheduler credential is invalid")
    return run_scheduled_freshness()
