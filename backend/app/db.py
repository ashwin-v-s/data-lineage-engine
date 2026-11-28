"""
backend/app/db.py
─────────────────
Supabase / PostgreSQL connection pool for Kairos.

Usage
─────
    from backend.app.db import get_conn

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT ...")
            rows = cur.fetchall()

The pool is created once at import time using the DATABASE_URL env var
(loaded from .env if present).  All routes import `get_conn` and use it
as a context manager – the connection is returned to the pool automatically.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Generator

import psycopg2
from psycopg2 import pool as pg_pool
from psycopg2.extras import RealDictCursor

from backend.app.settings import database_url


# ── Load .env (no-op if already in environment) ──────────────────────────────
# Walk up from this file's directory until we find a .env file (or run out of parents)
def _find_env_file() -> Path | None:
    here = Path(__file__).resolve().parent
    for candidate in [here, *here.parents]:
        env = candidate / ".env"
        if env.exists():
            return env
    return None

_env_file = _find_env_file()
if _env_file:
    try:
        from dotenv import load_dotenv
        load_dotenv(dotenv_path=_env_file, override=False)
    except ImportError:
        pass  # python-dotenv not installed; rely on real env vars

# ── Read connection string ────────────────────────────────────────────────────
# Accepts the aliases hosting integrations use (e.g. Vercel's Supabase
# integration exports POSTGRES_URL rather than DATABASE_URL).
DATABASE_URL: str | None = database_url()

# ── Connection pool (lazy singleton) ─────────────────────────────────────────
_pool: pg_pool.ThreadedConnectionPool | None = None
logger = logging.getLogger(__name__)

# Populated only after Supabase has verified the bearer token.  The database
# layer applies this identity to every transaction, so route SQL cannot omit
# workspace scoping accidentally.
_workspace_id: ContextVar[str | None] = ContextVar("kairos_workspace_id", default=None)


def set_workspace_id(workspace_id: str):
    return _workspace_id.set(workspace_id)


def reset_workspace_id(token) -> None:
    _workspace_id.reset(token)


def current_workspace_id() -> str | None:
    """Return the workspace bound to the current request context, if any."""
    return _workspace_id.get()


def _apply_workspace_scope(conn) -> None:
    workspace_id = _workspace_id.get()
    if not workspace_id:
        raise RuntimeError("Authenticated workspace context is missing")
    with conn.cursor() as cur:
        # The migration creates this restricted role and grants membership to
        # the database login used by the API.  RLS remains enabled even when
        # the connection string belongs to a privileged Supabase role.
        cur.execute("SET LOCAL ROLE kairos_app")
        cur.execute("SELECT current_user")
        row = cur.fetchone()
        role = row[0] if row else None
        if role != "kairos_app":
            raise RuntimeError(
                "Workspace scope refused: expected 'kairos_app' but the "
                f"connection is still '{role}' — RLS isolation is not applied."
            )
        cur.execute(
            "SELECT set_config('kairos.workspace_id', %s, true)",
            (workspace_id,),
        )


def provision_personal_workspace(user_id: str) -> str:
    """Create or return a user's workspace using the migration-owned function.

    This narrowly scoped call runs before SET ROLE; no route query gets a
    privileged connection.  The SQL function is SECURITY DEFINER and only
    returns the workspace for the supplied verified Supabase UUID.
    """
    pool = _get_pool()
    conn = pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT kairos_ensure_personal_workspace(%s)", (user_id,))
            row = cur.fetchone()
            if not row or not row[0]:
                raise RuntimeError("Workspace provisioning returned no workspace")
            workspace_id = str(row[0])
        conn.commit()
        return workspace_id
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)


def resolve_user_email(user_id: str) -> str | None:
    """Read a recipient's verified email from Supabase Auth.

    Notifications can be addressed to another workspace member, while
    ``workspace_member`` stores only user IDs.  This narrowly scoped lookup
    runs outside workspace RLS (like provisioning and API-key authentication),
    is never exposed to a client, and selects only the email for the supplied
    server-side user UUID.
    """
    if not user_id:
        return None
    pool = _get_pool()
    conn = pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT lower(btrim(email)) FROM auth.users WHERE id = %s::uuid",
                (user_id,),
            )
            row = cur.fetchone()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)
    return (row[0] or None) if row else None


def list_freshness_targets() -> list[dict[str, str]]:
    """Return due scheduled freshness targets before any workspace scope exists.

    The scheduled runner needs to discover targets across workspaces, then it
    re-enters each workspace through ``set_workspace_id`` before evaluating.
    This deliberately unscoped lookup returns only the two identifiers needed
    to start that work; no governance content is exposed.
    """
    pool = _get_pool()
    conn = pool.getconn()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT to_regclass('public.freshness_sla') AS sla, to_regclass('public.freshness_evaluation') AS evaluation")
            relations = cur.fetchone()
            if not relations or relations["sla"] is None or relations["evaluation"] is None:
                conn.commit()
                return []
            cur.execute(
                """
                SELECT s.workspace_id::text AS workspace_id,
                       s.dataset_id::text AS dataset_id
                FROM   freshness_sla s
                LEFT JOIN LATERAL (
                    SELECT e.evaluated_at
                    FROM   freshness_evaluation e
                    WHERE  e.dataset_id = s.dataset_id
                    ORDER  BY e.evaluated_at DESC
                    LIMIT  1
                ) latest ON true
                WHERE  s.paused = false
                  AND  s.evaluation_schedule <> 'manual'
                  AND  (
                       latest.evaluated_at IS NULL
                       OR latest.evaluated_at <= now() - CASE s.evaluation_schedule
                            WHEN '15m' THEN interval '15 minutes'
                            WHEN 'hourly' THEN interval '60 minutes'
                            WHEN 'daily' THEN interval '24 hours'
                          END
                  )
                ORDER BY s.workspace_id, s.dataset_id
                """
            )
            rows = [dict(row) for row in cur.fetchall()]
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)
    return rows


def authenticate_api_key(secret_hash: str) -> dict | None:
    """Resolve a hashed API key before any workspace scope exists.

    Key authentication happens before sign-in has named a workspace, so this is
    the one deliberately unscoped lookup in the layer.  It calls the
    SECURITY DEFINER function created by migration 0016, which returns only the
    key's own workspace, scopes and last-use timestamp.
    """
    pool = _get_pool()
    conn = pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT key_id::text, workspace_id::text, key_name, scopes, last_used_at "
                "FROM kairos_authenticate_api_key(%s)",
                (secret_hash,),
            )
            row = cur.fetchone()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)
    if not row:
        return None
    return {
        "key_id": row[0],
        "workspace_id": row[1],
        "name": row[2],
        "scopes": list(row[3] or []),
        "last_used_at": row[4],
    }


def _get_pool() -> pg_pool.ThreadedConnectionPool:
    """Return (and lazily create) the shared connection pool."""
    global _pool
    if _pool is None:
        if not DATABASE_URL:
            raise RuntimeError(
                "DATABASE_URL is not set. "
                "Create a .env file in the repo root with DATABASE_URL=<supabase-url>."
            )
        _pool = pg_pool.ThreadedConnectionPool(
            minconn=1,
            maxconn=10,
            dsn=DATABASE_URL,
            # Supabase pooler (port 6543) uses transaction-mode PgBouncer;
            # keep connections short-lived and do not use server-side cursors.
            connect_timeout=10,
        )
    return _pool


@contextmanager
def get_conn() -> Generator[psycopg2.extensions.connection, None, None]:
    """Yield a connection from the pool; return it when done.

    Example::

        with get_conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT id, name FROM dataset LIMIT 10")
                rows = cur.fetchall()
    """
    p = _get_pool()
    conn = p.getconn()
    try:
        _apply_workspace_scope(conn)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        p.putconn(conn)


class _PooledConnectionCompat:
    """Pooled psycopg2 connection exposed with the connection API expected by
    the audit / owner / metadata route modules.

    Those modules call ``get_db_connection()`` and then use
    ``conn.cursor(row_factory=dict)``, ``conn.commit()``, ``conn.rollback()``
    and ``conn.close()``.  ``close()`` returns the connection to the pool
    instead of closing it, and discards any uncommitted work.
    """

    def __init__(self, pool: pg_pool.ThreadedConnectionPool, conn) -> None:
        self._pool = pool
        self._conn = conn
        self._returned = False

    def cursor(self, *args, **kwargs):
        row_factory = kwargs.pop("row_factory", None)
        if row_factory is not None and "cursor_factory" not in kwargs:
            kwargs["cursor_factory"] = RealDictCursor
        return self._conn.cursor(*args, **kwargs)

    def commit(self) -> None:
        self._conn.commit()
        _apply_workspace_scope(self._conn)

    def rollback(self) -> None:
        self._conn.rollback()
        _apply_workspace_scope(self._conn)

    def close(self) -> None:
        if self._returned:
            return
        self._returned = True
        conn = self._conn
        try:
            if conn.closed:
                self._pool.putconn(conn, close=True)
            else:
                conn.rollback()  # drop any uncommitted work
                self._pool.putconn(conn)
        except Exception:
            pass

    def __del__(self) -> None:
        """Safety net: routes call ``conn.close()`` inside their ``try`` block,
        so an exception raised mid-query skips it.  Returning the connection
        here guarantees it is never permanently leaked from the pool."""
        try:
            self.close()
        except Exception:
            pass

    def __getattr__(self, name: str):
        return getattr(object.__getattribute__(self, "_conn"), name)


def get_db_connection() -> _PooledConnectionCompat:
    """Return a pooled connection for the audit / owner / metadata routes."""
    pool = _get_pool()
    conn = pool.getconn()
    try:
        _apply_workspace_scope(conn)
    except Exception:
        conn.rollback()
        pool.putconn(conn)
        raise
    return _PooledConnectionCompat(pool, conn)


def health_check() -> dict:
    """Quick connectivity check used by /health endpoint."""
    try:
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
        return {"db": "connected"}
    except Exception:
        logger.exception("Database health check failed")
        return {"db": "unavailable"}
