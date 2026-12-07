"""Periodic trawl runs and the daily hunt digest."""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import jso_hunt
from jso_core import db
from jso_core.clock import now, parse

from jobsearchos import notify, services, wiring
from jobsearchos.bootstrap import Ctx, open_ctx
from jobsearchos.config import Config, LiveConfig

log = logging.getLogger(__name__)

LAST_TRAWL_KEY = "last_trawl"
LAST_DIGEST_KEY = "last_digest"

Step = Callable[[Ctx, str], None]


def scheduler_loop(cfg: Config, stop: threading.Event, *, tick: float = 30.0) -> None:
    live = LiveConfig(cfg)
    while not stop.is_set():
        try:
            ctx = open_ctx(live.get(), actor="system")
            try:
                tick_once(ctx, now())
            finally:
                ctx.conn.close()
        except Exception:
            log.exception("scheduler tick failed")
        stop.wait(tick)


def tick_once(ctx: Ctx, now: str) -> None:
    steps: tuple[tuple[str, Step], ...] = (
        ("trawl", _trawl_step),
        ("digest", _digest_step),
    )
    for name, step in steps:
        try:
            step(ctx, now)
        except Exception:
            log.exception("scheduler %s step failed", name)


def _trawl_step(ctx: Ctx, stamp: str) -> None:
    last = _kv_get(ctx.conn, LAST_TRAWL_KEY)
    interval = timedelta(hours=ctx.cfg.trawl.every_hours)
    if last is not None and parse(stamp) - parse(last) < interval:
        return
    services.trawl_run(ctx)
    _kv_set(ctx.conn, LAST_TRAWL_KEY, stamp)


def _digest_step(ctx: Ctx, stamp: str) -> None:
    moment = parse(stamp)
    day = moment.strftime("%Y-%m-%d")
    if moment.hour != ctx.cfg.digest.hour_utc:
        return
    if _kv_get(ctx.conn, LAST_DIGEST_KEY) == day:
        return

    events = jso_hunt.mark_ghosted(
        ctx.conn,
        days=ctx.cfg.hunt.ghost_after_days,
        now=stamp,
    )
    wiring.dispatch(ctx, events)

    report: dict[str, Any] = jso_hunt.digest(ctx.conn, on=day)
    if ctx.cfg.digest.telegram and (report["due"] or report["upcoming"]):
        notify.send_telegram(jso_hunt.digest_markdown(report))
    _kv_set(ctx.conn, LAST_DIGEST_KEY, day)


def _kv_get(conn: sqlite3.Connection, key: str) -> str | None:
    found = db.row(conn.execute("SELECT value FROM kv WHERE key = ?", (key,)))
    return None if found is None else str(found["value"])


def _kv_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    with db.transaction(conn):
        conn.execute(
            """
            INSERT INTO kv (key, value) VALUES (?, ?)
            ON CONFLICT (key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
