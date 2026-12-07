"""Background task queue backed by the app database."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from jso_core import db
from jso_core.clock import now
from jso_core.errors import InvalidInput

from jobsearchos.adapters import trawl
from jobsearchos.bootstrap import Ctx, open_ctx
from jobsearchos.config import Config, LiveConfig

log = logging.getLogger(__name__)


def enqueue(ctx: Ctx, kind: str, *, subject: str | None = None, payload: dict | None = None) -> dict:
    if kind not in HANDLERS:
        raise InvalidInput(f"unknown task kind: {kind}")
    with db.transaction(ctx.conn):
        existing = db.row(
            ctx.conn.execute(
                """
                SELECT * FROM tasks
                WHERE kind = ? AND subject IS ? AND status IN ('queued', 'running')
                ORDER BY id ASC
                LIMIT 1
                """,
                (kind, subject),
            )
        )
        if existing is not None:
            return existing
        cursor = ctx.conn.execute(
            """
            INSERT INTO tasks (kind, subject, payload_json, status, actor, created_at)
            VALUES (?, ?, ?, 'queued', ?, ?)
            """,
            (kind, subject, db.dumps(payload or {}), ctx.actor, now()),
        )
        task_id = int(cursor.lastrowid)
    task = get_task(ctx, task_id)
    assert task is not None
    return task


def get_task(ctx: Ctx, task_id: int) -> dict | None:
    return db.row(ctx.conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)))


def list_tasks(
    ctx: Ctx,
    *,
    status: str | None = None,
    subject: str | None = None,
    limit: int = 50,
) -> list[dict]:
    where: list[str] = []
    params: list[Any] = []
    if status is not None:
        where.append("status = ?")
        params.append(status)
    if subject is not None:
        where.append("subject IS ?")
        params.append(subject)
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    return db.rows(
        ctx.conn.execute(
            f"SELECT * FROM tasks{clause} ORDER BY id DESC LIMIT ?",
            (*params, limit),
        )
    )


def run_next(ctx: Ctx, *, min_id: int = 0) -> dict | None:
    claimed = db.row(
        ctx.conn.execute(
            """
            UPDATE tasks
            SET status = 'running', started_at = ?
            WHERE id = (
                SELECT id FROM tasks WHERE status = 'queued' AND id >= ? ORDER BY id ASC LIMIT 1
            )
            RETURNING *
            """,
            (now(), min_id),
        )
    )
    if claimed is None:
        return None

    task_id = int(claimed["id"])
    handler = HANDLERS.get(str(claimed["kind"]))
    if handler is None:
        _finish(ctx, task_id, error=f"unknown task kind: {claimed['kind']}")
        return get_task(ctx, task_id)

    task_ctx = ctx.with_actor(str(claimed["actor"]))
    payload = claimed.get("payload") or {}
    try:
        result = handler(task_ctx, payload)
    except Exception as exc:
        log.exception("task %s (%s) failed", task_id, claimed["kind"])
        _finish(ctx, task_id, error=str(exc) or exc.__class__.__name__)
        return get_task(ctx, task_id)

    _finish(ctx, task_id, result=result)
    return get_task(ctx, task_id)


def worker_loop(cfg: Config, stop: threading.Event, *, idle_sleep: float = 1.0) -> None:
    live = LiveConfig(cfg)
    ctx = open_ctx(cfg, actor="system")
    try:
        recover(ctx)
        while not stop.is_set():
            current = live.get()
            if current is not ctx.cfg:
                ctx.conn.close()
                ctx = open_ctx(current, actor="system")
            if run_next(ctx) is None:
                stop.wait(idle_sleep)
    finally:
        ctx.conn.close()


def recover(ctx: Ctx) -> int:
    cursor = ctx.conn.execute("UPDATE tasks SET status = 'queued', started_at = NULL WHERE status = 'running'")
    return int(cursor.rowcount)


def _finish(
    ctx: Ctx,
    task_id: int,
    *,
    result: dict | None = None,
    error: str | None = None,
) -> None:
    status = "done" if error is None else "failed"
    with db.transaction(ctx.conn):
        ctx.conn.execute(
            """
            UPDATE tasks
            SET status = ?, result_json = ?, error = ?, finished_at = ?
            WHERE id = ?
            """,
            (status, None if result is None else db.dumps(result), error, now(), task_id),
        )


def _handle_trawl_run(ctx: Ctx, payload: dict) -> dict:
    from jobsearchos import wiring

    result = trawl.run_trawl(ctx.cfg)
    wiring.dispatch(ctx, trawl.run_events(result))
    return result


def _handle_evaluate(ctx: Ctx, payload: dict) -> dict:
    from jobsearchos import services

    return services.evaluate(
        ctx,
        str(payload["job_id"]),
        force=bool(payload.get("force", False)),
    )


def _handle_evaluate_batch(ctx: Ctx, payload: dict) -> dict:
    from jobsearchos import services

    return services.evaluate_new(ctx, int(payload["run_id"]))


def _handle_tailor(ctx: Ctx, payload: dict) -> dict:
    from jobsearchos import services

    return services.tailor(ctx, str(payload["job_id"]), str(payload["kind"]))


def _handle_prep(ctx: Ctx, payload: dict) -> dict:
    from jobsearchos import services

    stage = payload.get("stage")
    return services.prep(ctx, int(payload["app_id"]), None if stage is None else str(stage))


def _handle_counter(ctx: Ctx, payload: dict) -> dict:
    from jobsearchos import services

    target = payload.get("target")
    return services.counter(ctx, int(payload["app_id"]), None if target is None else int(target))


HANDLERS: dict[str, Callable[[Ctx, dict], dict]] = {
    "trawl_run": _handle_trawl_run,
    "evaluate": _handle_evaluate,
    "evaluate_batch": _handle_evaluate_batch,
    "tailor": _handle_tailor,
    "prep": _handle_prep,
    "counter": _handle_counter,
}
