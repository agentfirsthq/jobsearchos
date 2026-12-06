"""Tests for the background task queue."""

from __future__ import annotations

from pathlib import Path

import pytest
from jobsearchos.bootstrap import open_ctx
from jobsearchos.config import Config, DigestCfg, HuntCfg, MatchCfg, ServerCfg, TrawlCfg
from jobsearchos.tasks import enqueue, get_task, list_tasks, recover, run_next
from jobtrawl.models import NormalizedJob
from jobtrawl.store import Store
from jso_core import db
from jso_core.llm import FakeLLM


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


def _seed_job(root: Path) -> str:
    job = NormalizedJob(
        external_id="a1",
        source="ats",
        title="Python Engineer",
        company="Acme",
        url="https://example.com/a1",
        description="Build backend services in Python.",
        location="Berlin",
        country="Germany",
    )
    store = Store(str(root / "data" / "jobsearch.db"))
    try:
        run_id = store.start_run()
        store.upsert_many([job], run_id=run_id)
        store.finish_run(run_id, seen=1, new=1, gone=0)
    finally:
        store.close()
    return job.dedup_hash


@pytest.fixture
def ctx(tmp_path: Path):
    _write_profile(tmp_path)
    job_id = _seed_job(tmp_path)
    context = open_ctx(_config(tmp_path))
    context._llm = FakeLLM([{"score": 4, "summary": "good fit"}])
    try:
        yield context, job_id
    finally:
        context.conn.close()


def test_enqueue_deduplicates_queued_tasks(ctx) -> None:
    context, job_id = ctx

    first = enqueue(context, "evaluate", subject=f"match:{job_id}", payload={"job_id": job_id})
    second = enqueue(context, "evaluate", subject=f"match:{job_id}", payload={"job_id": job_id})
    third = enqueue(context, "evaluate", subject="match:other", payload={"job_id": "other"})

    assert first["id"] == second["id"]
    assert third["id"] != first["id"]
    assert len(list_tasks(context, subject=f"match:{job_id}")) == 1
    assert first["payload"] == {"job_id": job_id}
    assert first["status"] == "queued"


def test_recover_resets_running_tasks(ctx) -> None:
    context, job_id = ctx
    task = enqueue(context, "evaluate", subject=f"match:{job_id}", payload={"job_id": job_id})
    context.conn.execute("UPDATE tasks SET status = 'running' WHERE id = ?", (task["id"],))

    recovered = recover(context)

    assert recovered == 1
    assert get_task(context, task["id"])["status"] == "queued"


def test_run_next_runs_a_task_and_stores_the_result(ctx) -> None:
    context, job_id = ctx
    task = enqueue(context, "evaluate", subject=f"match:{job_id}", payload={"job_id": job_id})

    finished = run_next(context)

    assert finished is not None
    assert finished["id"] == task["id"]
    assert finished["status"] == "done"
    assert finished["result"]["job_id"] == job_id
    stored = db.row(context.conn.execute("SELECT * FROM matches WHERE job_id = ?", (job_id,)))
    assert stored is not None
    assert stored["score"] == 4


def test_run_next_stores_an_error_and_keeps_going(ctx) -> None:
    context, _ = ctx
    task = enqueue(context, "evaluate", subject="match:missing", payload={"job_id": "missing"})

    finished = run_next(context)

    assert finished is not None
    assert finished["id"] == task["id"]
    assert finished["status"] == "failed"
    assert "missing" in finished["error"]
    assert finished["result"] is None
    assert run_next(context) is None


def test_run_next_returns_none_on_an_empty_queue(ctx) -> None:
    context, _ = ctx

    assert run_next(context) is None


def test_run_next_skips_tasks_older_than_min_id(ctx) -> None:
    context, job_id = ctx
    older = enqueue(context, "evaluate", subject=f"match:{job_id}", payload={"job_id": job_id})

    assert run_next(context, min_id=older["id"] + 1) is None
    assert get_task(context, older["id"])["status"] == "queued"
