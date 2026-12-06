"""Tests for the trawl adapter."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from jobsearchos.adapters import trawl
from jobsearchos.config import Config, DigestCfg, HuntCfg, MatchCfg, ServerCfg, TrawlCfg
from jobtrawl import query
from jobtrawl.models import NormalizedJob
from jobtrawl.store import Store
from jso_core import db as core_db
from jso_core.records import Salary


@pytest.fixture
def store(tmp_path: Path):
    database = Store(str(tmp_path / "jobs.db"))
    try:
        yield database
    finally:
        database.close()


def _job(
    external_id: str,
    *,
    title: str = "Python Engineer",
    source: str = "ats",
    country: str = "Germany",
    description: str = "description",
    salary_min: int | None = None,
    salary_max: int | None = None,
    salary_currency: str | None = "EUR",
    posted_at: datetime | None = None,
    **kwargs,
) -> NormalizedJob:
    return NormalizedJob(
        external_id=external_id,
        source=source,
        title=title,
        company=f"ACME {external_id}",
        url=f"https://example.com/{external_id}",
        description=description,
        location="Berlin",
        salary_min=salary_min,
        salary_max=salary_max,
        salary_currency=salary_currency,
        posted_at=posted_at,
        country=country,
        **kwargs,
    )


def _seed(store: Store, jobs: list[NormalizedJob]) -> int:
    run_id = store.start_run()
    store.upsert_many(jobs, run_id=run_id)
    store.finish_run(run_id, seen=len(jobs), new=len(jobs), gone=0)
    return run_id


def _score(store: Store, job: NormalizedJob, score: int | None, **columns) -> None:
    assignments = ["score = ?"]
    values: list[object] = [score]
    for name, value in columns.items():
        assignments.append(f"{name} = ?")
        values.append(value)
    values.append(job.dedup_hash)
    store.conn.execute(f"UPDATE jobs SET {', '.join(assignments)} WHERE dedup_hash = ?", values)


def _config(db_path: Path | str, *, heuristic: bool = True) -> Config:
    path = Path(db_path)
    return Config(
        root=path.parent,
        data_dir=path.parent,
        db_path=path,
        docs_dir=path.parent / "documents",
        trawl=TrawlCfg(str(path.parent / "trawl.yaml"), 6.0, heuristic),
        match=MatchCfg(3, 50, True),
        hunt=HuntCfg(7, 21, True),
        digest=DigestCfg(7, True),
        server=ServerCfg("127.0.0.1", 8790),
    )


def test_to_record_maps_job_dict(store: Store) -> None:
    job = _job("a1", salary_min=100_000, salary_max=140_000, tags=["python"])
    run_id = _seed(store, [job])
    row = store.conn.execute("SELECT * FROM jobs WHERE dedup_hash = ?", (job.dedup_hash,)).fetchone()
    source = query.job_dict(row, run_id, with_description=True)

    record = trawl.to_record(source)

    assert record.job_id == job.dedup_hash
    assert record.title == "Python Engineer"
    assert record.company == "ACME a1"
    assert record.url == "https://example.com/a1"
    assert record.description == "description"
    assert record.location == "Berlin"
    assert record.remote_type == "unknown"
    assert record.country == "Germany"
    assert record.salary == Salary(min=100_000, max=140_000, currency="EUR")
    assert record.posted_at is None
    assert record.source == "ats"
    assert record.open is True
    assert record.prefilter_score is None
    assert record.ghost == tuple(source["ghost"])


def test_to_record_without_description_is_none() -> None:
    record = trawl.to_record(
        {
            "id": "job-1",
            "title": "Engineer",
            "source": "ats",
            "remote_type": "hybrid",
            "closed_at": None,
        }
    )

    assert record.description is None
    assert record.salary == Salary()


def test_new_open_jobs_filters(store: Store) -> None:
    jobs = [_job(f"job-{index}", description=f"desc {index}") for index in range(5)]
    run_id = _seed(store, jobs[:4])
    _score(store, jobs[0], 10)
    _score(store, jobs[1], 2)
    _score(store, jobs[2], 9, closed_at="2026-01-01T00:00:00Z")
    _score(store, jobs[3], 3)
    other_run = _seed(store, [jobs[4]])
    _score(store, jobs[4], 20)

    found = trawl.new_open_jobs(store.conn, run_id, min_prefilter=3, limit=10)

    assert [record.job_id for record in found] == [jobs[0].dedup_hash, jobs[3].dedup_hash]
    assert found[0].description == "desc 0"
    assert found[0].prefilter_score == 10
    assert trawl.new_open_jobs(store.conn, run_id, min_prefilter=3, limit=1) == found[:1]
    assert trawl.new_open_jobs(store.conn, other_run, min_prefilter=3, limit=10)[0].job_id == jobs[4].dedup_hash


def test_salary_stats_requires_five_rows(store: Store) -> None:
    _seed(store, [_job(f"job-{index}", salary_min=100_000, salary_max=100_000) for index in range(4)])

    assert trawl.salary_stats(store.conn, "Senior Python Engineer", "Germany", None) is None


def test_salary_stats_uses_title_country_and_currency(store: Store) -> None:
    recent = datetime.now(UTC)
    matching = [
        _job(f"job-{index}", salary_min=100_000 + index * 10_000, salary_max=100_000 + index * 10_000)
        for index in range(5)
    ]
    extras = [
        _job("usd", salary_min=200_000, salary_max=200_000, salary_currency="USD"),
        _job("france", country="France", salary_min=500_000, salary_max=500_000),
        _job("old", salary_min=100_000, salary_max=100_000, posted_at=recent - timedelta(days=400)),
        _job("designer", title="Product Designer", salary_min=100_000, salary_max=100_000),
        _job("unpaid", salary_min=None, salary_max=None, salary_currency=None),
    ]
    _seed(store, matching + extras)

    found = trawl.salary_stats(store.conn, "Senior Python Engineer", "Germany", None)

    assert found is not None
    assert found.n == 5
    assert found.currency == "EUR"
    assert found.p25 == 105_000
    assert found.p50 == 120_000
    assert found.p75 == 135_000
    assert trawl.salary_stats(store.conn, "Senior Python Engineer", "Germany", "USD") is None
    assert trawl.salary_stats(store.conn, "Senior Python Engineer", "Spain", None) is None


def test_read_helpers(store: Store) -> None:
    job = _job("a1")
    run_id = _seed(store, [job])

    record = trawl.get_job(store.conn, job.dedup_hash)

    assert record is not None
    assert record.job_id == job.dedup_hash
    assert record.description == "description"

    meta = trawl.get_job_meta(store.conn, job.dedup_hash)

    assert meta is not None
    assert meta["is_new"] is True
    assert meta["first_seen_at"] is not None
    assert meta["last_seen_at"] is not None
    assert meta["closed_at"] is None
    assert meta["tags"] == []
    assert trawl.get_job_meta(store.conn, "missing") is None

    total, items = trawl.search(store.conn, q="Python")

    assert total == 1
    assert items[0]["id"] == job.dedup_hash
    assert trawl.jobs_by_ids(store.conn, [job.dedup_hash, "missing"]).keys() == {job.dedup_hash}
    assert trawl.health(store.conn)["runs"][0]["id"] == run_id
    assert trawl.stats(store.conn)["total_open"] == 1


def test_empty_database_returns_empty_results(tmp_path: Path) -> None:
    conn = core_db.connect(str(tmp_path / "empty.db"))
    try:
        assert trawl.tables_exist(conn) is False
        assert trawl.get_job(conn, "job-1") is None
        assert trawl.get_job_meta(conn, "job-1") is None
        assert trawl.search(conn) == (0, [])
        assert trawl.new_open_jobs(conn, 1, min_prefilter=0, limit=10) == []
        assert trawl.jobs_by_ids(conn, ["job-1"]) == {}
        assert trawl.health(conn) == {}
        assert trawl.stats(conn) == {}
        assert trawl.salary_stats(conn, "Senior Python Engineer", None, None) is None
    finally:
        conn.close()


def test_run_trawl_runs_collect_then_score(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    job = _job("a1")
    run_id = _seed(store, [job])
    calls: list[tuple[list[str], dict]] = []

    def fake_run(command: list[str], **kwargs) -> SimpleNamespace:
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(trawl.subprocess, "run", fake_run)

    result = trawl.run_trawl(_config(store.db_path))

    assert result == {
        "ok": True,
        "run_id": run_id,
        "new": 1,
        "gone": 0,
        "closed": [],
        "error": None,
    }
    assert [command for command, _ in calls] == [
        [
            sys.executable,
            "-m",
            "jobtrawl.cli",
            "--db",
            str(store.db_path),
            "collect",
            "--config",
            str(Path(store.db_path).parent / "trawl.yaml"),
        ],
        [sys.executable, "-m", "jobtrawl.cli", "--db", str(store.db_path), "score", "--mode", "heuristic"],
    ]
    assert calls[0][1]["timeout"] == 7200
    assert calls[0][1]["capture_output"] is True


def test_run_trawl_skips_score_when_disabled(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    _seed(store, [_job("a1")])
    calls: list[list[str]] = []

    def fake_run(command: list[str], **kwargs) -> SimpleNamespace:
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(trawl.subprocess, "run", fake_run)

    trawl.run_trawl(_config(store.db_path, heuristic=False))

    assert len(calls) == 1
    assert calls[0][5] == "collect"


def test_run_trawl_reports_failure_and_logs_tail(
    store: Store, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _seed(store, [_job("a1")])
    output = "\n".join(f"line {index}" for index in range(25))

    def fake_run(command: list[str], **kwargs) -> SimpleNamespace:
        return SimpleNamespace(returncode=1, stdout=output, stderr="")

    monkeypatch.setattr(trawl.subprocess, "run", fake_run)

    result = trawl.run_trawl(_config(store.db_path))

    assert result["ok"] is False
    assert "exited with 1" in result["error"]
    assert "line 24" in caplog.text
    assert "line 4" not in caplog.text


def test_run_events_shapes_result() -> None:
    events = trawl.run_events(
        {"ok": True, "run_id": 7, "new": 2, "gone": 1, "closed": ["job-1", "job-2"], "error": None}
    )

    assert [event.kind for event in events] == ["trawl.run_finished", "trawl.job_closed", "trawl.job_closed"]
    assert all(event.actor == "system" for event in events)
    assert events[0].subject == "run:7"
    assert events[0].data == {"run_id": 7, "new": 2, "gone": 1}
    assert events[1].subject == "job:job-1"
    assert events[1].data == {"job_id": "job-1"}
