import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

_SCHEMA_VERSIONS_DDL = """
CREATE TABLE IF NOT EXISTS schema_versions (
    package TEXT PRIMARY KEY,
    version INTEGER NOT NULL
)
"""


def connect(path: str) -> sqlite3.Connection:
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def migrate(conn: sqlite3.Connection, package: str, steps: list[str]) -> int:
    conn.execute(_SCHEMA_VERSIONS_DDL)
    current = _stored_version(conn, package)
    for version, step in enumerate(steps[current:], start=current + 1):
        script = (
            "BEGIN IMMEDIATE;\n"
            f"{step}\n"
            f"INSERT INTO schema_versions (package, version) VALUES ({_sql_literal(package)}, {version}) "
            "ON CONFLICT(package) DO UPDATE SET version = excluded.version;\n"
            "COMMIT;"
        )
        try:
            conn.executescript(script)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return max(current, len(steps))


def rows(cur: sqlite3.Cursor) -> list[dict]:
    return [_decode(row) for row in cur.fetchall()]


def row(cur: sqlite3.Cursor) -> dict | None:
    fetched = cur.fetchone()
    return None if fetched is None else _decode(fetched)


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _stored_version(conn: sqlite3.Connection, package: str) -> int:
    found = conn.execute("SELECT version FROM schema_versions WHERE package = ?", (package,)).fetchone()
    return 0 if found is None else int(found[0])


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _decode(item: sqlite3.Row) -> dict:
    decoded: dict[str, Any] = {}
    for key, value in dict(item).items():
        if key.endswith("_json"):
            key = key.removesuffix("_json")
            value = None if value is None else json.loads(value)
        decoded[key] = value
    return decoded
