"""Tests for command-menu search and companies."""

from __future__ import annotations

from pathlib import Path

import jso_hunt
import pytest
from jobsearchos.adapters import trawl
from jobsearchos.bootstrap import open_ctx
from jobsearchos.config import Config, DigestCfg, HuntCfg, MatchCfg, ServerCfg, TrawlCfg
from jobsearchos.search import companies, search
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


def _job(external_id: str, title: str, company: str) -> NormalizedJob:
    return NormalizedJob(
        external_id=external_id,
        source="ats",
        title=title,
        company=company,
        url=f"https://example.com/{external_id}",
        description=f"{title} at {company}",
        location="Berlin",
        country="Germany",
    )


def _seed_jobs(path: Path) -> list[NormalizedJob]:
    jobs = [
        _job("a1", "Python Engineer", "Acme"),
        _job("a2", "Data Engineer", "Acme"),
        _job("a3", "Python Backend", "ACME"),
        _job("a4", "Designer", "Closed Co"),
    ]
    store = Store(str(path))
    try:
        run_id = store.start_run()
        store.upsert_many(jobs, run_id=run_id)
        store.finish_run(run_id, seen=len(jobs), new=len(jobs), gone=0)
        store.conn.execute(
            "UPDATE jobs SET closed_at = '2026-01-01T00:00:00Z' WHERE dedup_hash = ?",
            (jobs[3].dedup_hash,),
        )
        store.conn.commit()
    finally:
        store.close()
    return jobs


@pytest.fixture
def ctx(tmp_path: Path):
    path = tmp_path / "data" / "jobsearch.db"
    jobs = _seed_jobs(path)
    context = open_ctx(_config(tmp_path))
    try:
        yield context, jobs
    finally:
        context.conn.close()


def test_search_groups_results(ctx) -> None:
    context, jobs = ctx
    record = trawl.get_job(context.conn, jobs[0].dedup_hash)
    assert record is not None
    jso_hunt.create_application(context.conn, record, actor="you")
    jso_hunt.add_contact(context.conn, name="Jane Recruiter", company="Acme", role="Recruiter")
    context.conn.execute(
        """
        INSERT INTO matches (job_id, title, company, score, verdict, stage, reasons_json,
                             profile_hash, model, decided_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record.job_id,
            record.title,
            record.company,
            4,
            "shortlist",
            "llm",
            db.dumps({"summary": "good fit"}),
            "hash-1",
            "model",
            "agent",
            "2026-01-01T00:00:00Z",
            "2026-01-01T00:00:00Z",
        ),
    )
    context.conn.execute(
        """
        INSERT INTO documents (job_id, kind, version, source_md, pdf_path, origin,
                               profile_hash, model, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (record.job_id, "resume", 1, "resume", None, "generated", "hash-1", "model", "2026-01-02T00:00:00Z"),
    )

    found = search(context, "Python")

    assert set(found) == {"jobs", "applications", "contacts", "companies", "documents"}
    assert jobs[0].dedup_hash in {item["id"] for item in found["jobs"]}
    assert found["applications"][0]["title"] == "Python Engineer"
    assert found["documents"][0]["title"] == "Python Engineer"
    assert found["documents"][0]["subtitle"] == "Resume · v1"
    assert all(item["type"] == "job" for item in found["jobs"])
    assert all({"type", "id", "title", "subtitle"} == set(item) for items in found.values() for item in items)


def test_companies_merge_spelling_variants(ctx) -> None:
    context, jobs = ctx
    record = trawl.get_job(context.conn, jobs[0].dedup_hash)
    assert record is not None
    jso_hunt.create_application(context.conn, record, actor="you")
    jso_hunt.add_contact(context.conn, name="Jane", company="acme")

    other = trawl.get_job(context.conn, jobs[3].dedup_hash)
    assert other is not None
    jso_hunt.create_application(context.conn, other, actor="you", status="applied")

    result = companies(context)

    assert result["total"] == 2
    acme = next(item for item in result["items"] if item["name"] == "Acme")
    assert acme["open_jobs"] == 3
    assert acme["applications"] == {"draft": 1}
    assert acme["contacts"] == 1

    applied = companies(context, filter="applied")
    assert [item["name"] for item in applied["items"]] == ["Acme", "Closed Co"]

    hiring = companies(context, filter="hiring")
    assert [item["name"] for item in hiring["items"]] == ["Acme"]

    assert companies(context, q="closed")["total"] == 1

    second = companies(context, limit=1, offset=1)
    assert second["total"] == 2
    assert [item["name"] for item in second["items"]] == ["Closed Co"]
