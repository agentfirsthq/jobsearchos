"""Tests for the scheduler ticks."""

from __future__ import annotations

from pathlib import Path

import jso_hunt
import pytest
from jobsearchos import notify, services
from jobsearchos.adapters import trawl
from jobsearchos.bootstrap import Ctx, open_ctx
from jobsearchos.config import Config, DigestCfg, HuntCfg, MatchCfg, ServerCfg, TrawlCfg
from jobsearchos.scheduler import tick_once
from jobtrawl.models import NormalizedJob
from jobtrawl.store import Store
from jso_core import db


def _config(root: Path) -> Config:
    return Config(
        root=root,
        data_dir=root / "data",
        db_path=root / "data" / "jobsearch.db",
        docs_dir=root / "data" / "documents",
        trawl=TrawlCfg("config/trawl.yaml", 6.0, True),
        match=MatchCfg(3, 50, True),
        hunt=HuntCfg(7, 21, True),
        digest=DigestCfg(7, True),
        server=ServerCfg("127.0.0.1", 8790),
    )


def _write_profile(root: Path) -> None:
    config = root / "config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "profile.md").write_text("# About\n\nEngineer.\n", encoding="utf-8")
    (config / "resume.md").write_text("# Resume\n\nPython, Postgres.\n", encoding="utf-8")
    (config / "profile.yaml").write_text("filters:\n  roles: []\n", encoding="utf-8")


def _seed_jobs(root: Path, count: int) -> list[str]:
    jobs = [
        NormalizedJob(
            external_id=f"a{index}",
            source="ats",
            title=f"Python Engineer {index}",
            company="Acme",
            url=f"https://example.com/a{index}",
            description="Build backend services in Python.",
            location="Berlin",
            country="Germany",
        )
        for index in range(count)
    ]
    store = Store(str(root / "data" / "jobsearch.db"))
    try:
        run_id = store.start_run()
        store.upsert_many(jobs, run_id=run_id)
        store.finish_run(run_id, seen=len(jobs), new=len(jobs), gone=0)
    finally:
        store.close()
    return [job.dedup_hash for job in jobs]


def _app(ctx: Ctx, job_id: str, *, status: str = "applied", next_action_at: str | None = None) -> int:
    record = trawl.get_job(ctx.conn, job_id)
    assert record is not None
    application, _ = jso_hunt.create_application(ctx.conn, record, actor="you", status=status)
    if next_action_at is not None:
        ctx.conn.execute(
            "UPDATE applications SET next_action_at = ? WHERE id = ?",
            (next_action_at, application.id),
        )
    return application.id


def _tasks(ctx: Ctx, kind: str) -> int:
    found = db.row(ctx.conn.execute("SELECT COUNT(*) AS total FROM tasks WHERE kind = ?", (kind,)))
    assert found is not None
    return int(found["total"])


def _kv(ctx: Ctx, key: str) -> str | None:
    found = db.row(ctx.conn.execute("SELECT value FROM kv WHERE key = ?", (key,)))
    return None if found is None else str(found["value"])


def _status(ctx: Ctx, app_id: int) -> str:
    found = db.row(ctx.conn.execute("SELECT status FROM applications WHERE id = ?", (app_id,)))
    assert found is not None
    return str(found["status"])


@pytest.fixture
def ctx(tmp_path: Path):
    _write_profile(tmp_path)
    job_ids = _seed_jobs(tmp_path, 1)
    context = open_ctx(_config(tmp_path))
    try:
        yield context, job_ids
    finally:
        context.conn.close()


@pytest.fixture(autouse=True)
def sent(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    outbox: list[str] = []
    monkeypatch.setattr(notify, "send_telegram", lambda text: outbox.append(text) or True)
    return outbox


def test_trawl_is_enqueued_once_per_interval(ctx) -> None:
    context, _ = ctx

    tick_once(context, "2026-01-05T07:05:00Z")
    assert _tasks(context, "trawl_run") == 1
    assert _kv(context, "last_trawl") == "2026-01-05T07:05:00Z"

    context.conn.execute("UPDATE tasks SET status = 'done' WHERE kind = 'trawl_run'")
    tick_once(context, "2026-01-05T13:04:59Z")
    assert _tasks(context, "trawl_run") == 1

    tick_once(context, "2026-01-05T13:05:00Z")
    assert _tasks(context, "trawl_run") == 2
    assert _kv(context, "last_trawl") == "2026-01-05T13:05:00Z"


def test_digest_is_sent_once_per_day(ctx, sent: list[str]) -> None:
    context, job_ids = ctx
    app_id = _app(context, job_ids[0], next_action_at="2026-01-05T18:00:00Z")

    tick_once(context, "2026-01-05T07:00:00Z")
    assert len(sent) == 1
    assert sent[0].startswith("Hunt digest 2026-01-05")
    assert _kv(context, "last_digest") == "2026-01-05"

    tick_once(context, "2026-01-05T07:30:00Z")
    assert len(sent) == 1

    context.conn.execute(
        "UPDATE applications SET next_action_at = ? WHERE id = ?",
        ("2026-01-06T18:00:00Z", app_id),
    )
    tick_once(context, "2026-01-06T07:00:00Z")
    assert len(sent) == 2
    assert _kv(context, "last_digest") == "2026-01-06"


def test_digest_is_skipped_outside_the_configured_hour(ctx, sent: list[str]) -> None:
    context, job_ids = ctx
    _app(context, job_ids[0], next_action_at="2026-01-05T18:00:00Z")

    tick_once(context, "2026-01-05T08:00:00Z")

    assert sent == []
    assert _kv(context, "last_digest") is None


def test_ghosting_runs_with_the_digest(ctx) -> None:
    context, job_ids = ctx
    app_id = _app(context, job_ids[0])
    context.conn.execute(
        "UPDATE events SET at = ? WHERE application_id = ?",
        ("2025-12-01T00:00:00Z", app_id),
    )

    tick_once(context, "2026-01-05T07:00:00Z")

    assert _status(context, app_id) == "ghosted"


def test_failing_trawl_step_does_not_stop_the_digest(
    ctx,
    monkeypatch: pytest.MonkeyPatch,
    sent: list[str],
) -> None:
    context, job_ids = ctx
    _app(context, job_ids[0], next_action_at="2026-01-05T18:00:00Z")

    def boom(*args: object, **kwargs: object) -> dict:
        raise RuntimeError("trawl is down")

    monkeypatch.setattr(services, "trawl_run", boom)

    tick_once(context, "2026-01-05T07:00:00Z")

    assert len(sent) == 1
    assert _kv(context, "last_digest") == "2026-01-05"


def test_failing_digest_step_does_not_stop_the_trawl(
    ctx,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context, _ = ctx

    def boom(*args: object, **kwargs: object) -> dict:
        raise RuntimeError("digest is down")

    monkeypatch.setattr(jso_hunt, "digest", boom)

    tick_once(context, "2026-01-05T07:00:00Z")

    assert _tasks(context, "trawl_run") == 1
    assert _kv(context, "last_digest") is None
