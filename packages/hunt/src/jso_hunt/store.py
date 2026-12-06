"""Dataclasses and queries for hunt applications, events and related rows."""

import sqlite3
from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal

from jso_core.clock import now
from jso_core.db import dumps, row, rows, transaction
from jso_core.db import migrate as _migrate
from jso_core.errors import InvalidInput, NotFound

from jso_hunt.schema import MIGRATIONS

Status = Literal[
    "draft",
    "applied",
    "screening",
    "interview",
    "final",
    "offer",
    "accepted",
    "rejected",
    "withdrawn",
    "ghosted",
]
ACTIVE: frozenset[Status] = frozenset({"draft", "applied", "screening", "interview", "final", "offer"})
TERMINAL: frozenset[Status] = frozenset({"accepted", "rejected", "withdrawn", "ghosted"})
WAITING_ON_THEM: frozenset[Status] = frozenset({"applied", "screening"})

STATUSES: frozenset[Status] = ACTIVE | TERMINAL

EVENT_TYPES: frozenset[str] = frozenset(
    {
        "created",
        "status_change",
        "note",
        "email",
        "call",
        "interview",
        "posting_closed",
        "documents_changed",
        "prep_created",
        "offer_saved",
        "followup_due",
        "autofill",
    }
)
ACTORS: frozenset[str] = frozenset({"you", "agent", "system"})

_SORT_SQL = {
    "updated": "updated_at DESC, id DESC",
    "created": "created_at DESC, id DESC",
    "next_action": "next_action_at IS NULL, next_action_at ASC, id ASC",
}


@dataclass(frozen=True, slots=True)
class Application:
    id: int
    job_id: str
    title: str
    company: str | None
    url: str | None
    status: Status
    channel: str
    document_ids: tuple[int, ...]
    applied_at: str | None
    next_action: str | None
    next_action_at: str | None
    posting_closed_at: str | None
    notes: str
    created_at: str
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class TimelineEntry:
    id: int
    application_id: int
    type: str
    actor: str
    data: dict
    at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class Contact:
    id: int
    company: str | None
    name: str
    role: str | None
    email: str | None
    link: str | None
    relation: str
    notes: str
    created_at: str
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class Prep:
    id: int
    application_id: int
    stage: str
    pack: dict
    pack_md: str
    model: str | None
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class Offer:
    id: int
    application_id: int
    base: int | None
    bonus: int | None
    equity: str | None
    currency: str | None
    benefits: dict
    deadline: str | None
    notes: str
    created_at: str
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def migrate(conn: sqlite3.Connection) -> None:
    _migrate(conn, "hunt", MIGRATIONS)


def get_application(conn: sqlite3.Connection, app_id: int) -> Application | None:
    found = row(conn.execute("SELECT * FROM applications WHERE id = ?", (app_id,)))
    return None if found is None else _application(found)


def get_application_by_job(conn: sqlite3.Connection, job_id: str) -> Application | None:
    found = row(conn.execute("SELECT * FROM applications WHERE job_id = ?", (job_id,)))
    return None if found is None else _application(found)


def list_applications(
    conn: sqlite3.Connection,
    *,
    statuses: Collection[Status] | None = None,
    job_ids: Sequence[str] | None = None,
    due_before: str | None = None,
    company: str | None = None,
    sort: Literal["updated", "next_action", "created"] = "updated",
    limit: int = 200,
    offset: int = 0,
) -> tuple[int, list[Application]]:
    if sort not in _SORT_SQL:
        raise InvalidInput(f"unknown sort: {sort}")
    if statuses is not None and not statuses:
        return 0, []
    if job_ids is not None and not job_ids:
        return 0, []

    where: list[str] = []
    params: list[Any] = []
    if statuses is not None:
        where.append(f"status IN ({_placeholders(len(statuses))})")
        params.extend(statuses)
    if job_ids is not None:
        where.append(f"job_id IN ({_placeholders(len(job_ids))})")
        params.extend(job_ids)
    if due_before is not None:
        where.append("next_action_at IS NOT NULL AND next_action_at <= ?")
        params.append(due_before)
    if company is not None:
        where.append("company = ? COLLATE NOCASE")
        params.append(company)
    clause = f" WHERE {' AND '.join(where)}" if where else ""

    total_row = row(conn.execute(f"SELECT COUNT(*) AS n FROM applications{clause}", params))
    total = 0 if total_row is None else int(total_row["n"])
    found = rows(
        conn.execute(
            f"SELECT * FROM applications{clause} ORDER BY {_SORT_SQL[sort]} LIMIT ? OFFSET ?",
            [*params, limit, offset],
        )
    )
    return total, [_application(item) for item in found]


def add_event(
    conn: sqlite3.Connection,
    app_id: int,
    type: str,
    actor: str,
    data: dict | None = None,
    at: str | None = None,
) -> TimelineEntry:
    if type not in EVENT_TYPES:
        raise InvalidInput(f"unknown event type: {type}")
    if actor not in ACTORS:
        raise InvalidInput(f"unknown actor: {actor}")
    stamp = at or now()
    with transaction(conn):
        if get_application(conn, app_id) is None:
            raise NotFound(f"application {app_id}")
        cur = conn.execute(
            "INSERT INTO events (application_id, type, actor, data_json, at) VALUES (?, ?, ?, ?, ?)",
            (app_id, type, actor, dumps(data or {}), stamp),
        )
        conn.execute("UPDATE applications SET updated_at = ? WHERE id = ?", (now(), app_id))
        found = row(conn.execute("SELECT * FROM events WHERE id = ?", (cur.lastrowid,)))
    if found is None:
        raise NotFound(f"event {cur.lastrowid}")
    return _timeline_entry(found)


def list_events(conn: sqlite3.Connection, app_id: int) -> list[TimelineEntry]:
    found = rows(conn.execute("SELECT * FROM events WHERE application_id = ? ORDER BY at ASC, id ASC", (app_id,)))
    return [_timeline_entry(item) for item in found]


def counts_by_status(conn: sqlite3.Connection) -> dict[Status, int]:
    counts: dict[Status, int] = {status: 0 for status in STATUSES}
    for found in rows(conn.execute("SELECT status, COUNT(*) AS n FROM applications GROUP BY status")):
        counts[found["status"]] = int(found["n"])
    return counts


def _application(found: dict) -> Application:
    return Application(
        id=found["id"],
        job_id=found["job_id"],
        title=found["title"],
        company=found["company"],
        url=found["url"],
        status=found["status"],
        channel=found["channel"],
        document_ids=tuple(found["document_ids"] or ()),
        applied_at=found["applied_at"],
        next_action=found["next_action"],
        next_action_at=found["next_action_at"],
        posting_closed_at=found["posting_closed_at"],
        notes=found["notes"],
        created_at=found["created_at"],
        updated_at=found["updated_at"],
    )


def _timeline_entry(found: dict) -> TimelineEntry:
    return TimelineEntry(
        id=found["id"],
        application_id=found["application_id"],
        type=found["type"],
        actor=found["actor"],
        data=found["data"] or {},
        at=found["at"],
    )


def _placeholders(count: int) -> str:
    return ", ".join("?" for _ in range(count))
