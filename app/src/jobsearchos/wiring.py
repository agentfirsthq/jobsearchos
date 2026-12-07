"""Event wiring: a small ordered table of rules reacting to domain events."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

import jso_hunt
import jso_match
from jso_core import db
from jso_core.records import Event

from jobsearchos import notify
from jobsearchos.adapters import trawl
from jobsearchos.bootstrap import Ctx

log = logging.getLogger(__name__)

NOTIFY_KEY = "notify:shortlist"
NOTIFY_LIMIT = 15


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    on: str
    when: Callable[[Ctx, Event], bool]
    do: Callable[[Ctx, Event], None]


def dispatch(ctx: Ctx, events: list[Event]) -> None:
    for event in events:
        for rule in RULES:
            if rule.on != event.kind:
                continue
            try:
                if rule.when(ctx, event):
                    rule.do(ctx, event)
            except Exception:
                log.warning("wiring rule %s failed on %s", rule.id, event.kind, exc_info=True)


def flush_shortlist(ctx: Ctx) -> None:
    job_ids = _read_list(ctx.conn)
    if not job_ids:
        return
    selected = job_ids[:NOTIFY_LIMIT]
    try:
        _, matches = jso_match.list_matches(ctx.conn, job_ids=selected, limit=-1)
        matches_by_id = {match.job_id: match for match in matches}
        jobs = trawl.jobs_by_ids(ctx.conn, selected)
        lines = ["New shortlisted jobs", ""]
        for job_id in selected:
            match = matches_by_id.get(job_id)
            job = jobs.get(job_id) or {}
            title = match.title if match is not None else job.get("title", job_id)
            company = match.company if match is not None else job.get("company")
            score = match.score if match is not None else job.get("score")
            heading = f"*{title}*" + (f" — {company}" if company else "")
            heading += f" · {score}/5" if score is not None else " · not scored"
            lines.append(heading)
            url = job.get("url")
            if url:
                lines.append(url)
        notify.send_telegram("\n".join(lines))
    finally:
        _clear(ctx.conn)


def _r1_when(ctx: Ctx, event: Event) -> bool:
    return bool(ctx.cfg.match.auto_evaluate) and ctx.llm_ready() and int(event.data.get("new") or 0) > 0


def _r1_do(ctx: Ctx, event: Event) -> None:
    from jobsearchos import tasks

    run_id = event.data.get("run_id")
    subject = None if run_id is None else f"run:{run_id}"
    tasks.enqueue(ctx, "evaluate_batch", subject=subject, payload={"run_id": run_id})


def _r2_do(ctx: Ctx, event: Event) -> None:
    jso_hunt.record_posting_closed(ctx.conn, _job_id(event))


def _r3_when(ctx: Ctx, event: Event) -> bool:
    stage = event.data.get("to")
    if stage not in {"interview", "final"} or not ctx.cfg.hunt.auto_prep or not ctx.llm_ready():
        return False
    app_id = event.data.get("application_id")
    if app_id is None:
        return False
    return jso_hunt.latest_prep(ctx.conn, int(app_id), stage) is None


def _r3_do(ctx: Ctx, event: Event) -> None:
    from jobsearchos import tasks

    app_id = int(event.data["application_id"])
    stage = str(event.data["to"])
    tasks.enqueue(
        ctx,
        "prep",
        subject=f"application:{app_id}:{stage}",
        payload={"app_id": app_id, "stage": stage},
    )


def _r4_do(ctx: Ctx, event: Event) -> None:
    jso_hunt.save_offer(ctx.conn, int(event.data["application_id"]), actor=ctx.actor)


def _r5_when(ctx: Ctx, event: Event) -> bool:
    return event.data.get("verdict") == "shortlist" and event.actor == "system"


def _r5_do(ctx: Ctx, event: Event) -> None:
    _append_list(ctx.conn, _job_id(event))


def _r6_when(ctx: Ctx, event: Event) -> bool:
    job_id = event.data.get("job_id")
    if not job_id:
        return False
    found = db.row(ctx.conn.execute("SELECT status FROM applications WHERE job_id = ?", (job_id,)))
    if found is None or found["status"] != "applied":
        return False
    match = jso_match.get_match(ctx.conn, str(job_id))
    return match is not None and match.verdict != "shortlist"


def _r6_do(ctx: Ctx, event: Event) -> None:
    job_id = _job_id(event)
    jso_match.set_verdict(
        ctx.conn,
        job_id,
        "shortlist",
        actor="system",
        note="applied",
        profile_hash=ctx.profile().hash,
    )


def _job_id(event: Event) -> str:
    value = event.data.get("job_id")
    if value:
        return str(value)
    return event.subject.split(":", 1)[-1]


def _read_list(conn: sqlite3.Connection) -> list[str]:
    found = db.row(conn.execute("SELECT value FROM kv WHERE key = ?", (NOTIFY_KEY,)))
    if found is None:
        return []
    try:
        value = json.loads(found["value"])
    except (TypeError, ValueError):
        return []
    return [str(item) for item in value] if isinstance(value, list) else []


def _append_list(conn: sqlite3.Connection, job_id: str) -> None:
    with db.transaction(conn):
        items = _read_list(conn)
        if job_id in items:
            return
        items.append(job_id)
        conn.execute(
            """
            INSERT INTO kv (key, value) VALUES (?, ?)
            ON CONFLICT (key) DO UPDATE SET value = excluded.value
            """,
            (NOTIFY_KEY, json.dumps(items)),
        )


def _clear(conn: sqlite3.Connection) -> None:
    with db.transaction(conn):
        conn.execute("DELETE FROM kv WHERE key = ?", (NOTIFY_KEY,))


RULES: list[Rule] = [
    Rule("R1", "trawl.run_finished", _r1_when, _r1_do),
    Rule("R2", "trawl.job_closed", lambda ctx, event: True, _r2_do),
    Rule("R3", "hunt.status_changed", _r3_when, _r3_do),
    Rule("R4", "hunt.status_changed", lambda ctx, event: event.data.get("to") == "offer", _r4_do),
    Rule("R5", "match.evaluated", _r5_when, _r5_do),
    Rule("R6", "hunt.application_created", _r6_when, _r6_do),
]
