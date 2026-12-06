"""Saved views for the list objects."""

from __future__ import annotations

import sqlite3
from typing import Literal, TypedDict

from jso_core import db
from jso_core.errors import Conflict, NotFound


class ViewConfig(TypedDict):
    mode: Literal["table", "board"]
    filters: dict
    sort: str
    columns: list[str]
    group_by: str | None


_JOBS_COLUMNS = ["title", "company", "location", "remote", "salary", "score", "match", "status", "posted", "source"]
_SHORTLIST_COLUMNS = ["score", "title", "company", "summary", "verdict", "resume", "status", "updated"]
_PIPELINE_COLUMNS = ["title", "company", "status", "next_action", "next_action_at", "updated"]
_PEOPLE_COLUMNS = ["name", "company", "role", "email", "link", "relation", "updated"]
_DOCUMENTS_COLUMNS = ["job", "kind", "version", "origin", "created", "pdf"]
_COMPANIES_COLUMNS = ["name", "open_jobs", "applications", "contacts", "last_activity"]


def _view(
    mode: Literal["table", "board"],
    filters: dict,
    sort: str,
    columns: list[str],
    group_by: str | None = None,
) -> ViewConfig:
    return {"mode": mode, "filters": filters, "sort": sort, "columns": list(columns), "group_by": group_by}


BUILTIN: dict[str, list[tuple[str, ViewConfig]]] = {
    "jobs": [
        ("All open", _view("table", {}, "relevance", _JOBS_COLUMNS)),
        ("New since last run", _view("table", {"new_only": True}, "new", _JOBS_COLUMNS)),
        # no region filter in jobtrawl.query; add one there if EU-only matters
        ("Remote EU", _view("table", {"remote": "fully_remote", "country": ""}, "relevance", _JOBS_COLUMNS)),
        ("Prefilter passed", _view("table", {"min_score": 60}, "score", _JOBS_COLUMNS)),
        ("Hide ghosts", _view("table", {"hide_ghost": True}, "relevance", _JOBS_COLUMNS)),
    ],
    "shortlist": [
        (
            "To review",
            _view("table", {"verdict": "shortlist", "has_application": False}, "score", _SHORTLIST_COLUMNS),
        ),
        (
            "Needs resume",
            _view("table", {"verdict": "shortlist", "has_resume": False}, "score", _SHORTLIST_COLUMNS),
        ),
        ("Later", _view("table", {"verdict": "later"}, "score", _SHORTLIST_COLUMNS)),
        ("Rejected", _view("table", {"verdict": "reject"}, "score", _SHORTLIST_COLUMNS)),
    ],
    "pipeline": [
        ("Active", _view("board", {"status": "active"}, "updated", _PIPELINE_COLUMNS, "status")),
        (
            "Waiting on them",
            _view("table", {"status": ["applied", "screening"]}, "next_action", _PIPELINE_COLUMNS),
        ),
        (
            "Archived",
            _view("table", {"status": ["accepted", "rejected", "withdrawn", "ghosted"]}, "updated", _PIPELINE_COLUMNS),
        ),
    ],
    "people": [
        ("All", _view("table", {}, "name", _PEOPLE_COLUMNS)),
        ("Recruiters", _view("table", {"relation": "recruiter"}, "name", _PEOPLE_COLUMNS)),
        ("Referrers", _view("table", {"relation": "referrer"}, "name", _PEOPLE_COLUMNS)),
    ],
    "documents": [
        ("All", _view("table", {}, "created", _DOCUMENTS_COLUMNS)),
        ("Resumes", _view("table", {"kind": "resume"}, "created", _DOCUMENTS_COLUMNS)),
        ("Cover letters", _view("table", {"kind": "cover_letter"}, "created", _DOCUMENTS_COLUMNS)),
    ],
    "companies": [
        ("All", _view("table", {}, "name", _COMPANIES_COLUMNS)),
        ("Applied to", _view("table", {"filter": "applied"}, "name", _COMPANIES_COLUMNS)),
        ("Hiring now", _view("table", {"filter": "hiring"}, "name", _COMPANIES_COLUMNS)),
    ],
}


def seed_builtin(ctx) -> None:
    with db.transaction(ctx.conn):
        for object_name, specs in BUILTIN.items():
            for position, (name, config) in enumerate(specs):
                ctx.conn.execute(
                    """
                    INSERT INTO views (object, name, config_json, position, builtin)
                    VALUES (?, ?, ?, ?, 1)
                    ON CONFLICT (object, name) DO NOTHING
                    """,
                    (object_name, name, db.dumps(config), position),
                )


def list_views(ctx, object: str) -> list[dict]:
    found = db.rows(
        ctx.conn.execute(
            "SELECT * FROM views WHERE object = ? ORDER BY position ASC, id ASC",
            (object,),
        )
    )
    return [_to_view(item) for item in found]


def create_view(ctx, object: str, name: str, config: ViewConfig) -> dict:
    with db.transaction(ctx.conn):
        position = _next_position(ctx.conn, object)
        try:
            cursor = ctx.conn.execute(
                """
                INSERT INTO views (object, name, config_json, position, builtin)
                VALUES (?, ?, ?, ?, 0)
                """,
                (object, name, db.dumps(config), position),
            )
        except sqlite3.IntegrityError as exc:
            raise Conflict(f"view {name!r} already exists for {object}") from exc
        found = _require_view(ctx.conn, int(cursor.lastrowid))
    return _to_view(found)


def update_view(
    ctx,
    view_id: int,
    *,
    name: str | None = None,
    config: ViewConfig | None = None,
    position: int | None = None,
) -> dict:
    with db.transaction(ctx.conn):
        found = _require_view(ctx.conn, view_id)
        if found["builtin"]:
            raise Conflict(f"view {view_id} is builtin")
        updates: dict[str, object] = {}
        if name is not None:
            updates["name"] = name
        if config is not None:
            updates["config_json"] = db.dumps(config)
        if position is not None:
            updates["position"] = position
        if updates:
            assignments = ", ".join(f"{column} = ?" for column in updates)
            try:
                ctx.conn.execute(
                    f"UPDATE views SET {assignments} WHERE id = ?",
                    (*updates.values(), view_id),
                )
            except sqlite3.IntegrityError as exc:
                raise Conflict(f"view {name!r} already exists for {found['object']}") from exc
        found = _require_view(ctx.conn, view_id)
    return _to_view(found)


def delete_view(ctx, view_id: int) -> None:
    with db.transaction(ctx.conn):
        found = _require_view(ctx.conn, view_id)
        if found["builtin"]:
            raise Conflict(f"view {view_id} is builtin")
        ctx.conn.execute("DELETE FROM views WHERE id = ?", (view_id,))


def get_view(ctx, view_id: int) -> dict | None:
    found = db.row(ctx.conn.execute("SELECT * FROM views WHERE id = ?", (view_id,)))
    return None if found is None else _to_view(found)


def _next_position(conn: sqlite3.Connection, object: str) -> int:
    found = db.row(
        conn.execute("SELECT COALESCE(MAX(position), -1) + 1 AS next FROM views WHERE object = ?", (object,))
    )
    return 0 if found is None else int(found["next"])


def _require_view(conn: sqlite3.Connection, view_id: int) -> dict:
    found = db.row(conn.execute("SELECT * FROM views WHERE id = ?", (view_id,)))
    if found is None:
        raise NotFound(f"view {view_id}")
    return found


def _to_view(found: dict) -> dict:
    return {
        "id": int(found["id"]),
        "object": found["object"],
        "name": found["name"],
        "config": found["config"],
        "position": int(found["position"]),
        "builtin": bool(found["builtin"]),
    }
