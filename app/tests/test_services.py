"""Tests for the application services."""

from __future__ import annotations

from pathlib import Path

import jso_hunt
import pytest
from jobsearchos import services
from jobsearchos.adapters import trawl
from jobsearchos.bootstrap import open_ctx
from jobsearchos.config import Config, DigestCfg, HuntCfg, MatchCfg, ServerCfg, TrawlCfg
from jobtrawl.models import NormalizedJob
from jobtrawl.store import Store
from jso_core import db
from jso_core.clock import now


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


def _add_jobs(root: Path, count: int, start: int) -> None:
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
        for index in range(start, start + count)
    ]
    store = Store(str(root / "data" / "jobsearch.db"))
    try:
        run_id = store.start_run()
        store.upsert_many(jobs, run_id=run_id)
        store.finish_run(run_id, seen=len(jobs), new=len(jobs), gone=0)
    finally:
        store.close()


def _app(ctx, job_id: str, *, status: str = "draft"):
    record = trawl.get_job(ctx.conn, job_id)
    assert record is not None
    application, _ = jso_hunt.create_application(ctx.conn, record, actor="you", status=status)
    return application


def _add_match(
    ctx,
    job_id: str,
    *,
    verdict: str = "shortlist",
    stage: str = "llm",
    score: int | None = 4,
    profile_hash: str | None = None,
    created_at: str | None = None,
) -> None:
    stamp = created_at or now()
    ctx.conn.execute(
        """
        INSERT INTO matches (job_id, title, company, score, verdict, stage, reasons_json,
                             profile_hash, model, decided_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job_id,
            "Python Engineer",
            "Acme",
            score,
            verdict,
            stage,
            db.dumps({"summary": "fit"}),
            profile_hash or ctx.profile().hash,
            "model",
            "system",
            stamp,
            stamp,
        ),
    )


def _add_document(ctx, job_id: str, kind: str, version: int, stamp: str) -> int:
    cursor = ctx.conn.execute(
        """
        INSERT INTO documents (job_id, kind, version, source_md, pdf_path, origin,
                               profile_hash, model, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (job_id, kind, version, f"{kind} {version}", None, "generated", "hash", "model", stamp),
    )
    return int(cursor.lastrowid)


@pytest.fixture
def ctx(tmp_path: Path):
    _write_profile(tmp_path)
    job_ids = _seed_jobs(tmp_path, 5)
    context = open_ctx(_config(tmp_path))
    try:
        yield context, job_ids, tmp_path
    finally:
        context.conn.close()


def test_jobs_list_joins_matches_and_applications_without_n_plus_one(ctx) -> None:
    context, job_ids, root = ctx
    _add_match(context, job_ids[0])
    application = _app(context, job_ids[0])
    context.conn.execute("PRAGMA foreign_keys=OFF")

    first = _count_statements(context, lambda: services.jobs_list(context))
    items = first[1]["items"]
    by_id = {item["id"]: item for item in items}
    assert first[1]["total"] == len(job_ids)
    assert by_id[job_ids[0]]["match"]["verdict"] == "shortlist"
    assert by_id[job_ids[0]]["application"] == {"id": application.id, "status": "draft"}
    assert by_id[job_ids[1]]["match"] is None
    assert by_id[job_ids[1]]["application"] is None

    _add_jobs(root, 20, 4)
    second = _count_statements(context, lambda: services.jobs_list(context))

    assert second[1]["total"] == 24
    assert second[0] == first[0]


def _count_statements(context, action):
    statements: list[str] = []

    def trace(sql: str) -> None:
        statements.append(sql)

    context.conn.set_trace_callback(trace)
    try:
        result = action()
    finally:
        context.conn.set_trace_callback(None)
    return len(statements), result


def test_apply_picks_the_latest_resume_and_cover_letter(ctx) -> None:
    context, job_ids, _ = ctx
    _add_document(context, job_ids[0], "resume", 1, "2026-01-01T00:00:00Z")
    latest_resume = _add_document(context, job_ids[0], "resume", 2, "2026-01-02T00:00:00Z")
    cover = _add_document(context, job_ids[0], "cover_letter", 1, "2026-01-03T00:00:00Z")

    application = services.apply(context, job_ids[0], status="applied")

    assert list(application["document_ids"]) == [latest_resume, cover]
    assert application["status"] == "applied"


def test_shortlist_filters_by_application_resume_and_staleness(ctx) -> None:
    context, job_ids, _ = ctx
    _add_match(context, job_ids[0], profile_hash="old")
    _add_match(context, job_ids[1])
    _add_match(context, job_ids[2], verdict="later")
    _app(context, job_ids[0])
    job0_docs = _add_document(context, job_ids[0], "resume", 1, "2026-01-01T00:00:00Z")
    assert job0_docs > 0

    everything = services.shortlist(context)
    assert everything["total"] == 2

    applied = services.shortlist(context, has_application=True)
    assert [item["job_id"] for item in applied["items"]] == [job_ids[0]]

    no_app = services.shortlist(context, has_application=False)
    assert [item["job_id"] for item in no_app["items"]] == [job_ids[1]]

    stale = services.shortlist(context, stale=True)
    assert [item["job_id"] for item in stale["items"]] == [job_ids[0]]

    with_resume = services.shortlist(context, has_resume=True)
    assert [item["job_id"] for item in with_resume["items"]] == [job_ids[0]]


def test_today_buckets(ctx) -> None:
    context, job_ids, _ = ctx
    due = _app(context, job_ids[0])
    context.conn.execute(
        "UPDATE applications SET next_action_at = ? WHERE id = ?",
        ("2020-01-01T00:00:00Z", due.id),
    )
    interview = _app(context, job_ids[1], status="interview")
    jso_hunt.log(context.conn, interview.id, "interview", "Talked to the team", actor="you")

    _add_match(context, job_ids[2], created_at=now())

    closed = _app(context, job_ids[3], status="applied")
    ready = _app(context, job_ids[4])
    context.conn.execute(
        "UPDATE applications SET posting_closed_at = ? WHERE id = ?",
        (now(), closed.id),
    )

    context.conn.execute(
        """
        INSERT INTO tasks (kind, subject, payload_json, status, actor, created_at)
        VALUES ('evaluate', 'match:x', '{}', 'queued', 'you', ?)
        """,
        (now(),),
    )
    context.conn.execute(
        """
        INSERT INTO tasks (kind, subject, payload_json, status, actor, created_at, finished_at)
        VALUES ('evaluate', 'match:y', '{}', 'failed', 'you', ?, ?)
        """,
        (now(), now()),
    )

    result = services.today(context)

    assert [item["id"] for item in result["due"]] == [due.id]
    assert [item["id"] for item in result["ready"]] == [ready.id]
    assert [item["id"] for item in result["interviews"]] == [interview.id]
    assert result["interviews"][0]["latest_interview"]["data"]["text"] == "Talked to the team"
    assert [item["job_id"] for item in result["new_shortlist"]] == [job_ids[2]]
    assert [item["id"] for item in result["closed_postings"]] == [closed.id]
    assert result["tasks"]["queued"] >= 1
    assert result["tasks"]["failed_24h"] >= 1
    assert result["counts"]["interview"] == 1


def test_application_detail_collects_prep_offer_contacts_and_documents(ctx) -> None:
    context, job_ids, _ = ctx
    application = _app(context, job_ids[0])
    document_id = _add_document(context, job_ids[0], "resume", 1, now())
    context.conn.execute(
        "UPDATE applications SET document_ids_json = ? WHERE id = ?",
        (db.dumps([document_id]), application.id),
    )
    services.save_offer(context, application.id, base=100_000, currency="EUR")
    context.conn.execute(
        """
        INSERT INTO prep (application_id, stage, pack_json, pack_md, model, created_at)
        VALUES (?, 'interview', '{}', 'pack', NULL, ?)
        """,
        (application.id, now()),
    )
    contact = services.add_contact(context, name="Recruiter", company="Acme")
    services.link_contact(context, application.id, contact["id"])

    detail = services.application_detail(context, application.id)

    assert detail["application"]["id"] == application.id
    assert detail["offer"]["base"] == 100_000
    assert detail["prep"][0]["stage"] == "interview"
    assert detail["contacts"][0]["name"] == "Recruiter"
    assert detail["documents"][0]["id"] == document_id
    assert detail["job"]["title"] == "Python Engineer 0"
    assert detail["timeline"]


def test_profile_round_trip(ctx) -> None:
    context, _, _ = ctx

    saved = services.profile_save(context, about_md="# About\n\nUpdated.\n", filters={"roles": ["python"]})

    assert saved["about_md"] == "# About\n\nUpdated.\n"
    assert saved["filters"]["roles"] == ["python"]
    assert services.profile_get(context)["hash"] == saved["hash"]


def test_set_verdict_is_all_or_nothing(ctx) -> None:
    from jso_core.errors import InvalidInput, NotFound

    context, job_ids, _ = ctx
    with pytest.raises(InvalidInput):
        services.set_verdict(context, [job_ids[0]], "maybe")
    with pytest.raises(NotFound):
        services.set_verdict(context, [job_ids[0], "missing"], "shortlist")

    assert db.row(context.conn.execute("SELECT 1 FROM matches WHERE job_id = ?", (job_ids[0],))) is None


def test_update_application_is_atomic_and_uses_follow_up_days(ctx) -> None:
    from dataclasses import replace

    from jso_core.clock import add_days, today
    from jso_core.errors import InvalidInput

    context, job_ids, _ = ctx
    application = _app(context, job_ids[0])
    with pytest.raises(InvalidInput):
        services.update_application(context, application.id, status="applied", channel="bogus")
    assert services.application_detail(context, application.id)["application"]["status"] == "draft"

    context.cfg = replace(context.cfg, hunt=HuntCfg(2, 21, True))
    updated = services.update_application(context, application.id, status="applied")
    assert updated["next_action_at"] == add_days(today(), 2)


def test_applications_sort_by_next_action_puts_undated_last(ctx) -> None:
    from jso_core.errors import InvalidInput

    context, job_ids, _ = ctx
    late, undated, early = (_app(context, job_id) for job_id in job_ids[:3])
    services.update_application(context, late.id, next_action_at="2027-03-01")
    services.update_application(context, early.id, next_action_at="2027-01-01")

    ordered = services.applications(context, status="all", sort="next_action")["items"]
    assert [item["id"] for item in ordered] == [early.id, late.id, undated.id]
    with pytest.raises(InvalidInput):
        services.applications(context, sort="bogus")
