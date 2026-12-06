import sqlite3

import pytest
from jso_core import db


def test_connect_creates_missing_parent_dir(tmp_path) -> None:
    path = tmp_path / "nested" / "deeper" / "test.db"
    conn = db.connect(str(path))
    conn.close()
    assert path.exists()


def test_connect_configures_connection(tmp_path) -> None:
    conn = db.connect(str(tmp_path / "test.db"))
    try:
        assert conn.row_factory is sqlite3.Row
        assert conn.isolation_level is None
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        conn.close()


def test_connect_memory_works() -> None:
    conn = db.connect(":memory:")
    try:
        assert conn.execute("SELECT 1").fetchone()[0] == 1
    finally:
        conn.close()


def test_transaction_commits() -> None:
    conn = db.connect(":memory:")
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    with db.transaction(conn):
        conn.execute("INSERT INTO t (id) VALUES (1)")
    assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 1


def test_transaction_rolls_back_on_exception() -> None:
    conn = db.connect(":memory:")
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    with pytest.raises(RuntimeError), db.transaction(conn):
        conn.execute("INSERT INTO t (id) VALUES (1)")
        raise RuntimeError("boom")
    assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0


def test_transaction_is_reentrant() -> None:
    conn = db.connect(":memory:")
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    with db.transaction(conn):
        conn.execute("INSERT INTO t (id) VALUES (1)")
        with db.transaction(conn):
            conn.execute("INSERT INTO t (id) VALUES (2)")
            assert conn.in_transaction
    assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 2


def test_migrate_is_idempotent() -> None:
    conn = db.connect(":memory:")
    steps = ["CREATE TABLE a (id INTEGER PRIMARY KEY);"]
    assert db.migrate(conn, "pkg", steps) == 1
    assert db.migrate(conn, "pkg", steps) == 1
    assert conn.execute("SELECT version FROM schema_versions WHERE package = 'pkg'").fetchone()[0] == 1


def test_migrate_returns_zero_without_steps() -> None:
    conn = db.connect(":memory:")
    assert db.migrate(conn, "pkg", []) == 0


def test_migrate_applies_only_the_delta() -> None:
    conn = db.connect(":memory:")
    first = ["CREATE TABLE a (id INTEGER PRIMARY KEY);"]
    db.migrate(conn, "pkg", first)

    second = [*first, "CREATE TABLE b (id INTEGER PRIMARY KEY);"]
    assert db.migrate(conn, "pkg", second) == 2
    assert conn.execute("SELECT version FROM schema_versions WHERE package = 'pkg'").fetchone()[0] == 2

    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"a", "b"} <= tables


def test_migrate_tracks_packages_independently() -> None:
    conn = db.connect(":memory:")
    db.migrate(conn, "one", ["CREATE TABLE a (id INTEGER PRIMARY KEY);"])
    assert db.migrate(conn, "two", ["CREATE TABLE b (id INTEGER PRIMARY KEY);"]) == 1
    assert conn.execute("SELECT version FROM schema_versions WHERE package = 'one'").fetchone()[0] == 1


def test_failing_step_rolls_back_version_and_changes() -> None:
    conn = db.connect(":memory:")
    first = ["CREATE TABLE a (id INTEGER PRIMARY KEY);"]
    db.migrate(conn, "pkg", first)

    broken = [
        *first,
        "CREATE TABLE b (id INTEGER PRIMARY KEY);\nSELECT * FROM missing_table;",
    ]
    with pytest.raises(sqlite3.OperationalError):
        db.migrate(conn, "pkg", broken)

    assert conn.execute("SELECT version FROM schema_versions WHERE package = 'pkg'").fetchone()[0] == 1
    assert conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'b'").fetchone() is None
    assert not conn.in_transaction


def test_failing_first_step_leaves_no_version_row() -> None:
    conn = db.connect(":memory:")
    with pytest.raises(sqlite3.OperationalError):
        db.migrate(conn, "pkg", ["CREATE TABLE b (id INTEGER);\nSELECT * FROM missing_table;"])
    assert conn.execute("SELECT version FROM schema_versions WHERE package = 'pkg'").fetchone() is None


def test_rows_decodes_json_columns() -> None:
    conn = db.connect(":memory:")
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT, reasons_json TEXT)")
    conn.execute("INSERT INTO t (name, reasons_json) VALUES (?, ?)", ("x", db.dumps(["a", "b"])))

    result = db.rows(conn.execute("SELECT id, name, reasons_json FROM t"))

    assert result == [{"id": 1, "name": "x", "reasons": ["a", "b"]}]


def test_rows_keeps_plain_columns() -> None:
    conn = db.connect(":memory:")
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)")
    conn.execute("INSERT INTO t (name) VALUES ('x')")
    assert db.rows(conn.execute("SELECT * FROM t")) == [{"id": 1, "name": "x"}]


def test_row_returns_none_for_empty_cursor() -> None:
    conn = db.connect(":memory:")
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    assert db.row(conn.execute("SELECT * FROM t")) is None


def test_row_returns_single_dict() -> None:
    conn = db.connect(":memory:")
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, meta_json TEXT)")
    conn.execute("INSERT INTO t (meta_json) VALUES (?)", (db.dumps({"b": 1, "a": 2}),))
    assert db.row(conn.execute("SELECT * FROM t")) == {"id": 1, "meta": {"a": 2, "b": 1}}


def test_dumps_sorts_keys_and_keeps_unicode() -> None:
    assert db.dumps({"b": "café", "a": 1}) == '{"a": 1, "b": "café"}'


def test_failed_commit_leaves_no_open_transaction() -> None:
    conn = db.connect(":memory:")
    conn.executescript(
        "CREATE TABLE parent (id INTEGER PRIMARY KEY);"
        "CREATE TABLE child (id INTEGER PRIMARY KEY,"
        " parent_id INTEGER REFERENCES parent(id) DEFERRABLE INITIALLY DEFERRED);"
    )
    with pytest.raises(sqlite3.IntegrityError), db.transaction(conn):
        conn.execute("INSERT INTO child (parent_id) VALUES (99)")
    assert not conn.in_transaction
    with db.transaction(conn):
        conn.execute("INSERT INTO parent (id) VALUES (1)")
    assert not conn.in_transaction
