"""Tests for the merged timeline."""

from __future__ import annotations

from pathlib import Path

import jso_hunt
import pytest
from jobsearchos.adapters import trawl
from jobsearchos.bootstrap import open_ctx
from jobsearchos.config import Config, DigestCfg, HuntCfg, MatchCfg, ServerCfg, TrawlCfg
from jobsearchos.timeline import for_application, for_job
from jobtrawl.models import NormalizedJob
from jobtrawl.store import Store
from jso_core import db
from jso_core.errors import NotFound

FOUND_AT = "2026-01-01T00:00:00Z"
SCORED_AT = "2026-01-02T00:00:00Z"
DOCUMENT_AT = "2026-01-03T00:00:00Z"
CREATED_AT = "2026-01-04T00:00:00Z"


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


def _seed_job(path: Path) -> str:
    job = NormalizedJob(
        external_id="a1",
        source="ats",
        title="Python Engineer",
        company="Acme",
        url="https://example.com/a1",
        description="Build things",
        location="Berlin",
        country="Germany",
    )
    store = Store(str(path))
    try:
        run_id = store.start_run()
        store.upsert_many([job], run_id=run_id)
        store.finish_run(run_id, seen=1, new=1, gone=0)
        store.conn.execute(
            "UPDATE jobs SET scraped_at = ?, last_seen_at = ? WHERE dedup_hash = ?",
            (FOUND_AT, FOUND_AT, job.dedup_hash),
        )
        store.conn.commit()
    finally:
        store.close()
    return job.dedup_hash


def _seed_match_and_document(conn, job_id: str) -> None:
    conn.execute(
        """
        INSERT INTO matches (job_id, title, company, score, verdict, stage, reasons_json,
                             profile_hash, model, decided_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job_id,
            "Python Engineer",
            "Acme",
            4,
            "shortlist",
            "llm",
            db.dumps({"summary": "good fit"}),
            "hash-1",
            "model",
            "agent",
            SCORED_AT,
            SCORED_AT,
        ),
    )
    conn.execute(
        """
        INSERT INTO documents (job_id, kind, version, source_md, pdf_path, origin,
                               profile_hash, model, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (job_id, "resume", 1, "resume", None, "generated", "hash-1", "model", DOCUMENT_AT),
    )


@pytest.fixture
def ctx(tmp_path: Path):
    path = tmp_path / "data" / "jobsearch.db"
    job_id = _seed_job(path)
    context = open_ctx(_config(tmp_path))
    _seed_match_and_document(context.conn, job_id)
    try:
        yield context, job_id
    finally:
        context.conn.close()


def test_timeline_merges_and_orders_all_sources(ctx) -> None:
    context, job_id = ctx
    record = trawl.get_job(context.conn, job_id)
    assert record is not None
    application, _ = jso_hunt.create_application(context.conn, record, actor="you")
    context.conn.execute(
        "UPDATE events SET at = ? WHERE application_id = ? AND type = 'created'",
        (CREATED_AT, application.id),
    )

    entries = for_job(context, job_id)

    assert [entry["kind"] for entry in entries] == ["created", "document", "evaluated", "found"]
    assert entries[-1]["title"] == "Found on ats"
    assert entries[-1]["actor"] == "system"
    assert entries[2]["title"] == "Scored 4/5: good fit"
    assert entries[2]["actor"] == "agent"
    assert entries[1]["title"] == "Resume v1 generated"
    assert entries[1]["actor"] == "agent"
    assert entries[0]["title"] == "Application created (draft)"
    assert entries[0]["actor"] == "you"


def test_for_application_uses_the_job_sources(ctx) -> None:
    context, job_id = ctx
    record = trawl.get_job(context.conn, job_id)
    assert record is not None
    application, _ = jso_hunt.create_application(context.conn, record, actor="you")
    jso_hunt.set_status(context.conn, application.id, "interview", actor="you")
    context.conn.execute(
        "UPDATE events SET at = ? WHERE application_id = ? AND type = 'created'",
        (CREATED_AT, application.id),
    )
    context.conn.execute(
        "UPDATE events SET at = ? WHERE application_id = ? AND type = 'status_change'",
        ("2026-01-05T00:00:00Z", application.id),
    )

    entries = for_application(context, application.id)

    kinds = [entry["kind"] for entry in entries]
    assert kinds.index("status_change") < kinds.index("created")
    assert {"found", "evaluated", "document"} <= set(kinds)
    status = next(entry for entry in entries if entry["kind"] == "status_change")
    assert status["title"] == "Status: draft → interview"

    with pytest.raises(NotFound):
        for_application(context, 999)
