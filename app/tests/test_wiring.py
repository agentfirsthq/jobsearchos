"""Tests for the event wiring rules."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import jso_hunt
import pytest
from jobsearchos import services, wiring
from jobsearchos.adapters import trawl
from jobsearchos.bootstrap import open_ctx
from jobsearchos.config import Config, DigestCfg, HuntCfg, MatchCfg, ServerCfg, TrawlCfg
from jobsearchos.tasks import list_tasks
from jobtrawl.models import NormalizedJob
from jobtrawl.store import Store
from jso_core import db
from jso_core.records import Event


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


def _seed_jobs(root: Path) -> list[str]:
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
        for index in (1, 2)
    ]
    store = Store(str(root / "data" / "jobsearch.db"))
    try:
        run_id = store.start_run()
        store.upsert_many(jobs, run_id=run_id)
        store.finish_run(run_id, seen=len(jobs), new=len(jobs), gone=0)
    finally:
        store.close()
    return [job.dedup_hash for job in jobs]


def _event(kind: str, data: dict, *, actor: str = "system") -> Event:
    return Event(kind=kind, subject=f"{kind}:test", actor=actor, at="2026-01-01T00:00:00Z", data=data)


def _app(ctx, job_id: str, *, status: str = "draft"):
    record = trawl.get_job(ctx.conn, job_id)
    assert record is not None
    application, _ = jso_hunt.create_application(ctx.conn, record, actor="you", status=status)
    return application


def _add_prep(ctx, app_id: int, stage: str) -> None:
    ctx.conn.execute(
        """
        INSERT INTO prep (application_id, stage, pack_json, pack_md, model, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (app_id, stage, db.dumps({}), "prep", None, "2026-01-01T00:00:00Z"),
    )


@pytest.fixture
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_API_KEY", "test")
    _write_profile(tmp_path)
    job_ids = _seed_jobs(tmp_path)
    context = open_ctx(_config(tmp_path))
    try:
        yield context, job_ids
    finally:
        context.conn.close()


def test_r1_enqueues_evaluate_batch_only_when_configured_and_new(ctx) -> None:
    context, _ = ctx

    wiring.dispatch(context, [_event("trawl.run_finished", {"run_id": 1, "new": 2})])
    queued = [task for task in list_tasks(context, subject="run:1") if task["kind"] == "evaluate_batch"]
    assert len(queued) == 1
    assert queued[0]["payload"] == {"run_id": 1}

    wiring.dispatch(context, [_event("trawl.run_finished", {"run_id": 2, "new": 0})])
    assert list_tasks(context, subject="run:2") == []

    context.cfg = replace(context.cfg, match=replace(context.cfg.match, auto_evaluate=False))
    wiring.dispatch(context, [_event("trawl.run_finished", {"run_id": 3, "new": 1})])
    assert list_tasks(context, subject="run:3") == []


def test_r1_skips_evaluation_without_an_llm_key(ctx, monkeypatch: pytest.MonkeyPatch) -> None:
    context, _ = ctx
    monkeypatch.delenv("LLM_API_KEY")

    wiring.dispatch(context, [_event("trawl.run_finished", {"run_id": 4, "new": 3})])
    assert list_tasks(context, subject="run:4") == []


def test_r2_records_a_closed_posting(ctx) -> None:
    context, job_ids = ctx
    application = _app(context, job_ids[0])

    wiring.dispatch(context, [_event("trawl.job_closed", {"job_id": job_ids[0]})])

    found = db.row(context.conn.execute("SELECT * FROM applications WHERE id = ?", (application.id,)))
    assert found is not None
    assert found["posting_closed_at"] is not None


def test_r3_enqueues_prep_when_missing(ctx) -> None:
    context, job_ids = ctx
    application = _app(context, job_ids[0])

    wiring.dispatch(
        context,
        [
            _event(
                "hunt.status_changed",
                {"application_id": application.id, "from": "screening", "to": "interview"},
            )
        ],
    )

    tasks = list_tasks(context, subject=f"application:{application.id}:interview")
    assert len(tasks) == 1
    assert tasks[0]["payload"] == {"app_id": application.id, "stage": "interview"}

    other = _app(context, job_ids[1])
    _add_prep(context, other.id, "final")
    wiring.dispatch(
        context,
        [_event("hunt.status_changed", {"application_id": other.id, "from": "interview", "to": "final"})],
    )
    assert list_tasks(context, subject=f"application:{other.id}:final") == []


def test_r4_creates_an_empty_offer(ctx) -> None:
    context, job_ids = ctx
    application = _app(context, job_ids[0])

    wiring.dispatch(
        context,
        [_event("hunt.status_changed", {"application_id": application.id, "from": "final", "to": "offer"})],
    )

    found = db.row(context.conn.execute("SELECT * FROM offers WHERE application_id = ?", (application.id,)))
    assert found is not None
    assert found["base"] is None


def test_r5_collects_system_shortlist_job_ids(ctx) -> None:
    context, job_ids = ctx

    wiring.dispatch(
        context,
        [_event("match.evaluated", {"job_id": job_ids[0], "verdict": "shortlist", "score": 4})],
    )
    wiring.dispatch(
        context,
        [
            _event(
                "match.evaluated",
                {"job_id": job_ids[1], "verdict": "shortlist", "score": 4},
                actor="you",
            )
        ],
    )

    found = db.row(context.conn.execute("SELECT value FROM kv WHERE key = ?", (wiring.NOTIFY_KEY,)))
    assert found is not None
    assert json.loads(found["value"]) == [job_ids[0]]


def test_r6_makes_the_pipeline_agree_with_the_shortlist(ctx) -> None:
    context, job_ids = ctx
    context.conn.execute(
        """
        INSERT INTO matches (job_id, title, company, score, verdict, stage, reasons_json,
                             profile_hash, model, decided_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job_ids[0],
            "Python Engineer 1",
            "Acme",
            2,
            "reject",
            "llm",
            db.dumps({"summary": "no"}),
            "old",
            "model",
            "system",
            "2026-01-01T00:00:00Z",
            "2026-01-01T00:00:00Z",
        ),
    )
    record = trawl.get_job(context.conn, job_ids[0])
    assert record is not None
    _, events = jso_hunt.create_application(context.conn, record, actor="you", status="applied")

    wiring.dispatch(context, events)

    found = db.row(context.conn.execute("SELECT * FROM matches WHERE job_id = ?", (job_ids[0],)))
    assert found is not None
    assert found["verdict"] == "shortlist"
    assert found["stage"] == "manual"
    assert found["reasons"]["note"] == "applied"


def test_a_failing_rule_does_not_break_the_service_call(ctx, monkeypatch: pytest.MonkeyPatch) -> None:
    context, job_ids = ctx

    def failing(ctx, event) -> None:
        raise RuntimeError("boom")

    bad = wiring.Rule("BAD", "match.evaluated", lambda ctx, event: True, failing)
    monkeypatch.setattr(wiring, "RULES", [bad, *wiring.RULES])

    result = services.set_verdict(context, [job_ids[0]], "later")

    assert result == {"updated": 1}
    found = db.row(context.conn.execute("SELECT * FROM matches WHERE job_id = ?", (job_ids[0],)))
    assert found is not None
    assert found["verdict"] == "later"


def test_rules_do_not_fire_outside_their_conditions(ctx) -> None:
    context, job_ids = ctx
    application = _app(context, job_ids[0])
    context.cfg = replace(context.cfg, hunt=HuntCfg(7, 21, False))

    wiring.dispatch(
        context,
        [
            _event("hunt.status_changed", {"application_id": application.id, "from": "draft", "to": "applied"}),
            _event("hunt.status_changed", {"application_id": application.id, "from": "screening", "to": "interview"}),
        ],
    )

    assert list_tasks(context) == []
    assert db.row(context.conn.execute("SELECT 1 FROM offers WHERE application_id = ?", (application.id,))) is None


def test_r6_needs_a_match_and_does_not_queue_a_shortlist_notice(ctx) -> None:
    context, job_ids = ctx
    record = trawl.get_job(context.conn, job_ids[1])
    assert record is not None
    _, events = jso_hunt.create_application(context.conn, record, actor="you", status="applied")

    wiring.dispatch(context, events)

    assert db.row(context.conn.execute("SELECT 1 FROM matches WHERE job_id = ?", (job_ids[1],))) is None
    assert db.row(context.conn.execute("SELECT 1 FROM kv WHERE key = ?", (wiring.NOTIFY_KEY,))) is None
