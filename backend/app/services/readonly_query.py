"""Fail-closed read-only SQL execution against an authorized source connection.

This module is the only place Kairos reads source rows for assertions. It is
deliberately narrow:

* one statement, ``SELECT`` or ``WITH`` only;
* no comments, no statement chaining, no DML/DDL/administrative keywords;
* the connection carries ``default_transaction_read_only=on`` and a statement
  timeout, so a mistake in the parser still cannot write;
* rows are capped and the caller is told when the cap was hit.

It never logs SQL parameters, credentials or row values.
"""
from __future__ import annotations

import re
from typing import Any, Sequence

import psycopg2
from psycopg2.extras import RealDictCursor

DEFAULT_MAX_ROWS = 1000
DEFAULT_TIMEOUT_MS = 5000
MAX_SQL_CHARS = 20000

_FORBIDDEN_KEYWORDS = re.compile(
    r"\b("
    r"insert|update|delete|merge|upsert|drop|alter|create|truncate|"
    r"grant|revoke|copy|call|do|vacuum|analyze|reindex|comment|refresh|"
    r"set|reset|listen|notify|unlisten|prepare|execute|deallocate|"
    r"lock|begin|commit|rollback|savepoint|release|"
    r"into|pg_sleep|pg_terminate_backend|pg_cancel_backend|dblink"
    r")\b",
    re.IGNORECASE,
)

_STRING_LITERAL = re.compile(r"'(?:[^']|'')*'")


class ReadOnlyQueryRejected(ValueError):
    """The statement is not an acceptable read-only query."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _without_literals(sql: str) -> str:
    """Blank out string literals so keyword/semicolon checks see only SQL."""
    return _STRING_LITERAL.sub("''", sql)


def validate_read_only_sql(sql: str) -> str:
    """Return the normalised statement or raise :class:`ReadOnlyQueryRejected`."""
    if not isinstance(sql, str):
        raise ReadOnlyQueryRejected("SQL_NOT_TEXT", "The assertion SQL must be a string.")
    statement = sql.strip()
    if not statement:
        raise ReadOnlyQueryRejected("SQL_EMPTY", "The assertion SQL is empty.")
    if len(statement) > MAX_SQL_CHARS:
        raise ReadOnlyQueryRejected(
            "SQL_TOO_LONG", f"The assertion SQL exceeds {MAX_SQL_CHARS} characters."
        )

    if statement.endswith(";"):
        statement = statement[:-1].rstrip()

    scanned = _without_literals(statement)
    if ";" in scanned:
        raise ReadOnlyQueryRejected(
            "SQL_MULTIPLE_STATEMENTS", "Only a single SQL statement is allowed."
        )
    if "--" in scanned or "/*" in scanned:
        raise ReadOnlyQueryRejected(
            "SQL_COMMENTS_NOT_ALLOWED", "SQL comments are not allowed in assertions."
        )
    if not re.match(r"(?is)^\s*(select|with)\b", scanned):
        raise ReadOnlyQueryRejected(
            "SQL_NOT_SELECT", "Only SELECT (or WITH ... SELECT) statements are allowed."
        )

    match = _FORBIDDEN_KEYWORDS.search(scanned)
    if match:
        raise ReadOnlyQueryRejected(
            "SQL_FORBIDDEN_KEYWORD",
            f"The statement contains a forbidden keyword: {match.group(1).lower()}.",
        )
    return statement


def run_read_only_query(
    config: Any,
    sql: str,
    params: Sequence[Any] | None = None,
    *,
    max_rows: int = DEFAULT_MAX_ROWS,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> dict[str, Any]:
    """Execute one validated read-only statement and return bounded results.

    ``config`` needs ``host``, ``port``, ``dbname``, ``user`` and ``password``
    attributes (``PostgresSourceConfig`` satisfies this). The returned dict has
    ``rows`` (at most ``max_rows``), ``row_count``, ``truncated`` and ``columns``.
    """
    statement = validate_read_only_sql(sql)
    row_cap = max(1, min(int(max_rows), DEFAULT_MAX_ROWS))
    timeout = max(100, min(int(timeout_ms), 30000))

    connection = psycopg2.connect(
        host=getattr(config, "host"),
        port=int(getattr(config, "port")),
        dbname=getattr(config, "dbname"),
        user=getattr(config, "user"),
        password=getattr(config, "password"),
        connect_timeout=10,
        options=(
            f"-c statement_timeout={timeout} "
            "-c default_transaction_read_only=on "
            "-c idle_in_transaction_session_timeout=15000"
        ),
    )
    try:
        connection.set_session(readonly=True, autocommit=False)
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(statement, tuple(params) if params else None)
            columns = [column.name for column in (cursor.description or [])]
            fetched = cursor.fetchmany(row_cap + 1)
        truncated = len(fetched) > row_cap
        rows = [dict(row) for row in fetched[:row_cap]]
        return {
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
            "columns": columns,
        }
    finally:
        try:
            connection.rollback()
        finally:
            connection.close()
