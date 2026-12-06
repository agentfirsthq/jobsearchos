"""Follow-up scheduling, ghosting and the daily digest."""

import sqlite3
from collections.abc import Callable
from typing import Any

from jso_core.clock import add_days, parse, today
from jso_core.clock import now as clock_now
from jso_core.db import row
from jso_core.errors import NotFound
from jso_core.records import Event

from jso_hunt.pipeline import set_status, update_application
from jso_hunt.store import (
    ACTIVE,
    WAITING_ON_THEM,
    Application,
    counts_by_status,
    get_application,
    list_applications,
)

MAX_ITEMS = 15
MAX_CHARS = 3999


def due(conn: sqlite3.Connection, *, on: str | None = None) -> list[Application]:
    boundary = _end_of_day(on or today())
    _, found = list_applications(conn, statuses=ACTIVE, due_before=boundary, sort="next_action", limit=-1)
    return found


def snooze(conn: sqlite3.Connection, app_id: int, until: str, *, actor: str) -> Application:
    app = get_application(conn, app_id)
    if app is None:
        raise NotFound(f"application {app_id}")
    return update_application(
        conn,
        app_id,
        actor=actor,
        next_action=app.next_action or "Follow up",
        next_action_at=until,
    )


def mark_ghosted(
    conn: sqlite3.Connection,
    *,
    days: int = 21,
    now: str | None = None,
) -> list[Event]:
    stamp = now or clock_now()
    cutoff = parse(add_days(stamp, -days))
    _, waiting = list_applications(conn, statuses=WAITING_ON_THEM, limit=-1)

    events: list[Event] = []
    for app in waiting:
        newest = row(conn.execute("SELECT MAX(at) AS newest FROM events WHERE application_id = ?", (app.id,)))
        latest = None if newest is None else newest["newest"]
        if latest is None or parse(latest) >= cutoff:
            continue
        _, app_events = set_status(
            conn,
            app.id,
            "ghosted",
            actor="system",
            note=f"No reply in {days} days",
        )
        events.extend(app_events)
    return events


def digest(
    conn: sqlite3.Connection,
    *,
    on: str | None = None,
    upcoming_days: int = 3,
) -> dict[str, Any]:
    date = parse(on or today()).strftime("%Y-%m-%d")
    due_apps = due(conn, on=date)
    due_ids = {app.id for app in due_apps}

    start = _end_of_day(date)
    end = _end_of_day(add_days(date, upcoming_days))
    _, active = list_applications(conn, statuses=ACTIVE, limit=-1)
    upcoming = [
        app
        for app in active
        if app.id not in due_ids and app.next_action_at is not None and start < app.next_action_at <= end
    ]
    upcoming.sort(key=lambda app: parse(app.next_action_at or ""))

    return {
        "date": date,
        "due": [_due_item(app) for app in due_apps],
        "upcoming": [_upcoming_item(app) for app in upcoming],
        "counts": dict(counts_by_status(conn)),
    }


def digest_markdown(d: dict[str, Any]) -> str:
    lines = [f"Hunt digest {d.get('date', '')}", ""]
    lines.extend(_section("Due", d.get("due", []), _due_line))
    lines.extend(_section("Upcoming", d.get("upcoming", []), _upcoming_line))

    counts = d.get("counts") or {}
    parts = [f"{status} {count}" for status, count in counts.items() if count]
    lines.append("Counts: " + (" · ".join(parts) if parts else "all clear"))
    text = "\n".join(lines).strip() + "\n"
    return text[:MAX_CHARS]


def _end_of_day(value: str) -> str:
    return f"{parse(value).strftime('%Y-%m-%d')}T23:59:59Z"


def _due_item(app: Application) -> dict[str, Any]:
    return {
        "id": app.id,
        "title": app.title,
        "company": app.company,
        "status": app.status,
        "next_action": app.next_action,
        "next_action_at": app.next_action_at,
    }


def _upcoming_item(app: Application) -> dict[str, Any]:
    return {
        "id": app.id,
        "title": app.title,
        "company": app.company,
        "next_action": app.next_action,
        "next_action_at": app.next_action_at,
    }


def _section(
    title: str,
    items: list[dict[str, Any]],
    render: Callable[[dict[str, Any]], str],
) -> list[str]:
    if not items:
        return [f"{title}: none", ""]
    lines = [f"{title} ({len(items)})"]
    lines.extend(f"- {render(item)}" for item in items[:MAX_ITEMS])
    if len(items) > MAX_ITEMS:
        lines.append(f"+{len(items) - MAX_ITEMS} more")
    lines.append("")
    return lines


def _due_line(item: dict[str, Any]) -> str:
    company = item.get("company") or "?"
    action = item.get("next_action") or "follow up"
    return f"{item.get('title', '?')} @ {company} [{item.get('status', '')}] {action}"


def _upcoming_line(item: dict[str, Any]) -> str:
    company = item.get("company") or "?"
    action = item.get("next_action") or "follow up"
    return f"{item.get('title', '?')} @ {company} {action} ({item.get('next_action_at', '')})"
