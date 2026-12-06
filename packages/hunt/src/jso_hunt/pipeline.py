"""Application pipeline: status side effects, timeline rows and emitted events."""

import sqlite3
from collections.abc import Sequence
from typing import Any, Literal

from jso_core.clock import add_days, now, parse, today
from jso_core.db import dumps, row, transaction
from jso_core.errors import Conflict, InvalidInput, NotFound
from jso_core.records import Event, JobRecord

from jso_hunt.store import (
    ACTORS,
    STATUSES,
    TERMINAL,
    Application,
    Status,
    TimelineEntry,
    add_event,
    get_application,
    get_application_by_job,
)

LogType = Literal["note", "email", "call", "interview"]

_LOG_TYPES: frozenset[str] = frozenset({"note", "email", "call", "interview"})
_CHANNELS: frozenset[str] = frozenset({"ats", "site", "email", "referral", "recruiter", "other"})
_CLEARING_STATUSES: frozenset[str] = frozenset({"screening", "interview", "final"})


def create_application(
    conn: sqlite3.Connection,
    job: JobRecord,
    *,
    actor: str,
    status: Status = "draft",
    channel: str = "site",
    document_ids: Sequence[int] = (),
    notes: str = "",
) -> tuple[Application, list[Event]]:
    _check_status(status)
    _check_actor(actor)
    _check_channel(channel)
    existing = get_application_by_job(conn, job.job_id)
    if existing is not None:
        raise Conflict(f"job {job.job_id} already has application {existing.id}")

    stamp = now()
    with transaction(conn):
        cur = conn.execute(
            """
            INSERT INTO applications (job_id, title, company, url, status, channel,
                                      document_ids_json, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job.job_id,
                job.title,
                job.company,
                job.url,
                status,
                channel,
                dumps(list(document_ids)),
                notes,
                stamp,
                stamp,
            ),
        )
        app_id = int(cur.lastrowid)
        app = _require_application(conn, app_id)
        if status != "draft":
            _update(conn, app_id, _status_updates(conn, app, status), stamp)
        add_event(conn, app_id, "created", actor, {"status": status}, at=stamp)
        if not job.open:
            _update(conn, app_id, {"posting_closed_at": stamp}, stamp)
            add_event(conn, app_id, "posting_closed", "system", at=stamp)
        app = _require_application(conn, app_id)

    event = Event(
        kind="hunt.application_created",
        subject=f"application:{app.id}",
        actor=actor,
        at=stamp,
        data={"application_id": app.id, "job_id": job.job_id},
    )
    return app, [event]


def set_status(
    conn: sqlite3.Connection,
    app_id: int,
    status: Status,
    *,
    actor: str,
    next_action: str | None = None,
    next_action_at: str | None = None,
    note: str = "",
    follow_up_days: int = 7,
) -> tuple[Application, list[Event]]:
    _check_status(status)
    _check_actor(actor)
    with transaction(conn):
        app = _require_application(conn, app_id)
        if status == app.status:
            return app, []

        stamp = now()
        previous = app.status
        updates = _status_updates(
            conn,
            app,
            status,
            next_action=next_action,
            next_action_at=next_action_at,
            follow_up_days=follow_up_days,
        )
        _update(conn, app_id, {**updates, "status": status}, stamp)
        add_event(
            conn,
            app_id,
            "status_change",
            actor,
            {"from": previous, "to": status, "note": note},
            at=stamp,
        )
        app = _require_application(conn, app_id)

    event = Event(
        kind="hunt.status_changed",
        subject=f"application:{app.id}",
        actor=actor,
        at=stamp,
        data={"application_id": app.id, "from": previous, "to": status},
    )
    return app, [event]


def update_application(
    conn: sqlite3.Connection,
    app_id: int,
    *,
    actor: str,
    channel: str | None = None,
    notes: str | None = None,
    next_action: str | None = None,
    next_action_at: str | None = None,
    clear_next_action: bool = False,
    document_ids: Sequence[int] | None = None,
) -> Application:
    _check_actor(actor)
    with transaction(conn):
        app = _require_application(conn, app_id)
        updates: dict[str, Any] = {}
        if channel is not None:
            _check_channel(channel)
            updates["channel"] = channel
        if notes is not None:
            updates["notes"] = notes
        if next_action is not None:
            updates["next_action"] = next_action
        if next_action_at is not None:
            updates["next_action_at"] = next_action_at
        if clear_next_action:
            updates["next_action"] = None
            updates["next_action_at"] = None
        if updates:
            _update(conn, app_id, updates)

        if document_ids is not None:
            wanted = tuple(document_ids)
            if wanted != app.document_ids:
                _update(conn, app_id, {"document_ids_json": dumps(list(wanted))})
                add_event(conn, app_id, "documents_changed", actor, {"document_ids": list(wanted)})

        return _require_application(conn, app_id)


def log(
    conn: sqlite3.Connection,
    app_id: int,
    type: LogType,
    text: str,
    *,
    actor: str,
    at: str | None = None,
    extra: dict | None = None,
) -> TimelineEntry:
    if type not in _LOG_TYPES:
        raise InvalidInput(f"unknown log type: {type}")
    _check_actor(actor)
    data = {"text": text, **(extra or {})}

    with transaction(conn):
        _require_application(conn, app_id)
        entry = add_event(conn, app_id, type, actor, data, at=at)
        scheduled_at = data.get("scheduled_at")
        if type == "interview" and scheduled_at is not None and parse(scheduled_at) > parse(now()):
            _update(conn, app_id, {"next_action_at": scheduled_at})
    return entry


def record_posting_closed(
    conn: sqlite3.Connection,
    job_id: str,
    *,
    at: str | None = None,
) -> Application | None:
    stamp = at or now()
    with transaction(conn):
        app = get_application_by_job(conn, job_id)
        if app is None or app.posting_closed_at is not None:
            return None
        _update(conn, app.id, {"posting_closed_at": stamp}, stamp)
        add_event(conn, app.id, "posting_closed", "system", at=stamp)
        return _require_application(conn, app.id)


def delete_application(conn: sqlite3.Connection, app_id: int) -> None:
    with transaction(conn):
        _require_application(conn, app_id)
        conn.execute("DELETE FROM applications WHERE id = ?", (app_id,))


def _status_updates(
    conn: sqlite3.Connection,
    app: Application,
    status: Status,
    *,
    next_action: str | None = None,
    next_action_at: str | None = None,
    follow_up_days: int = 7,
) -> dict[str, Any]:
    if status == "draft":
        return {}
    if status == "applied":
        updates: dict[str, Any] = {}
        if app.applied_at is None:
            updates["applied_at"] = now()
        if app.next_action_at is None:
            updates["next_action"] = "Follow up"
            updates["next_action_at"] = add_days(today(), follow_up_days)
        return updates
    if status in _CLEARING_STATUSES:
        return {"next_action": next_action, "next_action_at": next_action_at}
    if status == "offer":
        found = row(conn.execute("SELECT deadline FROM offers WHERE application_id = ?", (app.id,)))
        return {
            "next_action": "Decide on offer",
            "next_action_at": None if found is None else found["deadline"],
        }
    if status in TERMINAL:
        return {"next_action": None, "next_action_at": None}
    raise InvalidInput(f"unknown status: {status}")


def _update(
    conn: sqlite3.Connection,
    app_id: int,
    updates: dict[str, Any],
    at: str | None = None,
) -> None:
    if not updates:
        return
    assignments = ", ".join(f"{column} = ?" for column in updates)
    conn.execute(
        f"UPDATE applications SET {assignments}, updated_at = ? WHERE id = ?",
        [*updates.values(), at or now(), app_id],
    )


def _require_application(conn: sqlite3.Connection, app_id: int) -> Application:
    found = get_application(conn, app_id)
    if found is None:
        raise NotFound(f"application {app_id}")
    return found


def _check_channel(channel: str) -> None:
    if channel not in _CHANNELS:
        raise InvalidInput(f"unknown channel: {channel}")


def _check_status(status: str) -> None:
    if status not in STATUSES:
        raise InvalidInput(f"unknown status: {status}")


def _check_actor(actor: str) -> None:
    if actor not in ACTORS:
        raise InvalidInput(f"unknown actor: {actor}")
