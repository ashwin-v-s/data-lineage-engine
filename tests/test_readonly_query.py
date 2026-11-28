"""Offline tests for the fail-closed read-only query runner.

No database is contacted: the connection double records the settings the runner
applies and returns a fixed result set.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.app.services import readonly_query
from backend.app.services.readonly_query import (
    ReadOnlyQueryRejected,
    run_read_only_query,
    validate_read_only_sql,
)


@pytest.mark.parametrize(
    "sql,code",
    [
        ("INSERT INTO t VALUES (1)", "SQL_NOT_SELECT"),
        ("UPDATE t SET a = 1", "SQL_NOT_SELECT"),
        ("DELETE FROM t", "SQL_NOT_SELECT"),
        ("SELECT 1; DROP TABLE t", "SQL_MULTIPLE_STATEMENTS"),
        ("SELECT * FROM t -- trailing", "SQL_COMMENTS_NOT_ALLOWED"),
        ("SELECT * FROM t /* block */", "SQL_COMMENTS_NOT_ALLOWED"),
        ("SELECT * INTO copy FROM t", "SQL_FORBIDDEN_KEYWORD"),
        ("SELECT pg_sleep(10)", "SQL_FORBIDDEN_KEYWORD"),
        ("", "SQL_EMPTY"),
    ],
)
def test_rejects_unsafe_statements(sql, code):
    with pytest.raises(ReadOnlyQueryRejected) as exc:
        validate_read_only_sql(sql)
    assert exc.value.code == code


def test_accepts_select_and_with_and_strips_one_trailing_semicolon():
    assert validate_read_only_sql("SELECT 1;") == "SELECT 1"
    assert validate_read_only_sql("WITH x AS (SELECT 1) SELECT * FROM x").startswith("WITH x")


def test_keywords_inside_string_literals_are_not_rejected():
    assert "delete" in validate_read_only_sql("SELECT 'delete' AS note")


class _Cursor:
    def __init__(self):
        self.rows = [{"n": 1}, {"n": 2}, {"n": 3}]
        self.description = [SimpleNamespace(name="n")]

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def execute(self, statement, params):
        self.statement = statement
        self.params = params

    def fetchmany(self, size):
        return self.rows[:size]


class _Connection:
    def __init__(self):
        self.cursor_instance = _Cursor()
        self.session = None
        self.rolled_back = False
        self.closed = False

    def set_session(self, **kwargs):
        self.session = kwargs

    def cursor(self, **_kwargs):
        return self.cursor_instance

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


def test_runner_caps_rows_and_forces_a_read_only_session(monkeypatch):
    connection = _Connection()
    captured = {}

    def fake_connect(**kwargs):
        captured.update(kwargs)
        return connection

    monkeypatch.setattr(readonly_query.psycopg2, "connect", fake_connect)
    config = SimpleNamespace(host="db", port=5432, dbname="sales", user="reader", password="secret")

    outcome = run_read_only_query(config, "SELECT n FROM t", max_rows=2)

    assert outcome["row_count"] == 2
    assert outcome["truncated"] is True
    assert outcome["columns"] == ["n"]
    assert connection.session == {"readonly": True, "autocommit": False}
    assert "default_transaction_read_only=on" in captured["options"]
    assert "statement_timeout=5000" in captured["options"]
    assert connection.rolled_back is True
    assert connection.closed is True


def test_runner_never_executes_a_rejected_statement(monkeypatch):
    monkeypatch.setattr(
        readonly_query.psycopg2,
        "connect",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("must not connect")),
    )
    config = SimpleNamespace(host="db", port=5432, dbname="sales", user="reader", password="secret")
    with pytest.raises(ReadOnlyQueryRejected):
        run_read_only_query(config, "DELETE FROM t")
