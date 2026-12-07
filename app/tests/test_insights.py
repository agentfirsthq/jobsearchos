"""Tests for the read-only analytics behind the dashboard and the os_market / os_insights / os_agent_activity tools."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import jso_hunt
import pytest
from jobsearchos import insights, server, services
from jobsearchos.adapters import trawl
from jobsearchos.bootstrap import Ctx, open_ctx
from jobsearchos.config import Config, DigestCfg, HuntCfg, MatchCfg, ServerCfg, TrawlCfg
from jobsearchos.mcp_server import build_tools
from jobtrawl.models import NormalizedJob
from jobtrawl.store import Store
from jso_core import db
from jso_core.clock import add_days, now, parse, today
from jso_core.errors import InvalidInput

STATUS_ORDER = [
    "draft",
    "applied",
    "screening",
    "interview",
    "final",
    "offer",
    "accepted",
    "rejected",
    "withdrawn",
    "ghosted",
]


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


def _monday(days_ago: int = 0) -> date:
    day = date.fromisoformat(today()) - timedelta(days=days_ago)
    return day - timedelta(days=day.weekday())


def _week_stamp(weeks_back: int, extra_days: int = 0) -> str:
    start = _monday() - timedelta(weeks=weeks_back) + timedelta(days=extra_days)
    return f"{start.isoformat()}T12:00:00+00:00"


# idx: (score, closed_weeks_back, skills, country, remote, salary, scraped_weeks_back, verdict)
JOB_SPECS: list[dict[str, Any]] = [
    {
        "score": 95,
        "skills": "Python,PostgreSQL",
        "country": "Germany",
        "remote": "fully_remote",
        "salary": (60000, 80000, "EUR"),
        "scraped": 0,
        "verdict": "shortlist",
    },
    {
        "score": 65,
        "skills": "Python,Docker",
        "country": "Germany",
        "remote": "fully_remote",
        "salary": (70000, 90000, "EUR"),
        "scraped": 1,
        "verdict": "reject",
    },
    {
        "score": 70,
        "skills": "Rust,Docker",
        "country": "France",
        "remote": "hybrid",
        "salary": (50000, 70000, "EUR"),
        "scraped": 1,
        "verdict": "later",
    },
    {
        "score": 5,
        "skills": "Rust",
        "country": "USA",
        "remote": "onsite",
        "salary": (100000, 120000, "USD"),
        "scraped": 2,
        "verdict": None,
    },
    {
        "score": 100,
        "skills": "Python",
        "country": "USA",
        "remote": "fully_remote",
        "salary": (90000, 90000, "USD"),
        "scraped": 2,
        "verdict": "shortlist",
    },
    {
        "score": None,
        "skills": "",
        "country": "Unknown",
        "remote": "unknown",
        "salary": (None, None, None),
        "scraped": None,
        "verdict": None,
    },
    {
        "score": 40,
        "skills": "Python,Java",
        "country": "Germany",
        "remote": "fully_remote",
        "salary": (None, None, None),
        "scraped": 9,
        "verdict": "reject",
        "closed": (1, 2),
    },
    {
        "score": 89,
        "skills": "",
        "country": "USA",
        "remote": "hybrid",
        "salary": (50000, None, None),
        "scraped": 3,
        "verdict": "reject",
    },
    {
        "score": 90,
        "skills": "PostgreSQL,Python",
        "country": "Germany",
        "remote": "fully_remote",
        "salary": (None, None, None),
        "scraped": 7,
        "verdict": None,
    },
    {
        "score": 19,
        "skills": "Go",
        "country": "Germany",
        "remote": "fully_remote",
        "salary": (None, None, None),
        "scraped": 10,
        "verdict": None,
    },
]


def _seed_jobs(root: Path) -> list[str]:
    jobs = [
        NormalizedJob(
            external_id=f"j{index}",
            source="ats",
            title=f"Engineer {index}",
            company=f"Company {index}",
            url=f"https://example.com/j{index}",
            description=f"Build things {index}.",
            location="Berlin",
            country="Germany",
        )
        for index in range(len(JOB_SPECS))
    ]
    store = Store(str(root / "data" / "jobsearch.db"))
    try:
        run_id = store.start_run()
        store.upsert_many(jobs, run_id=run_id)
        store.finish_run(run_id, seen=len(jobs), new=len(jobs), gone=0)
        for job, spec in zip(jobs, JOB_SPECS, strict=True):
            scraped = None if spec["scraped"] is None else _week_stamp(spec["scraped"])
            closed = None if "closed" not in spec else _week_stamp(*spec["closed"])
            minimum, maximum, currency = spec["salary"]
            store.conn.execute(
                """
                UPDATE jobs SET score = ?, skills = ?, country = ?, remote_type = ?, salary_min = ?,
                  salary_max = ?, salary_currency = ?, scraped_at = ?, closed_at = ?
                WHERE dedup_hash = ?
                """,
                (
                    spec["score"],
                    spec["skills"],
                    spec["country"],
                    spec["remote"],
                    minimum,
                    maximum,
                    currency,
                    scraped,
                    closed,
                    job.dedup_hash,
                ),
            )
        store.conn.commit()
    finally:
        store.close()
    return [job.dedup_hash for job in jobs]


def _add_match(ctx: Ctx, job_id: str, verdict: str) -> None:
    stamp = now()
    ctx.conn.execute(
        """
        INSERT INTO matches (job_id, title, company, score, verdict, stage, reasons_json,
                             profile_hash, model, decided_by, created_at, updated_at)
        VALUES (?, 'Engineer', 'Acme', 3, ?, 'llm', '{}', 'hash', 'model', 'system', ?, ?)
        """,
        (job_id, verdict, stamp, stamp),
    )


def _add_task(ctx: Ctx, kind: str, status: str, days_ago: int, subject: str | None = None, actor: str = "agent") -> int:
    stamp = add_days(now(), -days_ago)
    finished = stamp if status in ("done", "failed") else None
    cursor = ctx.conn.execute(
        """
        INSERT INTO tasks (kind, subject, status, actor, created_at, finished_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (kind, subject, status, actor, stamp, finished),
    )
    return int(cursor.lastrowid)


def _add_document(ctx: Ctx, job_id: str, kind: str, version: int, origin: str) -> None:
    ctx.conn.execute(
        """
        INSERT INTO documents (job_id, kind, version, source_md, origin, profile_hash, created_at)
        VALUES (?, ?, ?, '# Doc', ?, 'hash', ?)
        """,
        (job_id, kind, version, origin, now()),
    )


def _application(ctx: Ctx, job_id: str, created_days_ago: int, path: list[tuple[str, int]], actor: str = "you") -> int:
    """Create a draft application and walk it through `path` of (status, days ago), then backdate its rows."""
    record = trawl.get_job(ctx.conn, job_id)
    assert record is not None
    application, _ = jso_hunt.create_application(ctx.conn, record, actor=actor, status="draft")
    for status, _ in path:
        jso_hunt.set_status(ctx.conn, application.id, status, actor=actor, note="", follow_up_days=7)
    ctx.conn.execute(
        "UPDATE events SET at = ? WHERE application_id = ? AND type = 'created'",
        (add_days(now(), -created_days_ago), application.id),
    )
    changes = db.rows(
        ctx.conn.execute(
            "SELECT id FROM events WHERE application_id = ? AND type = 'status_change' ORDER BY id",
            (application.id,),
        )
    )
    for event, (_, days_ago) in zip(changes, path, strict=True):
        ctx.conn.execute("UPDATE events SET at = ? WHERE id = ?", (add_days(now(), -days_ago), event["id"]))
    applied = [days for status, days in path if status == "applied"]
    ctx.conn.execute(
        "UPDATE applications SET created_at = ?, applied_at = ?, next_action_at = NULL WHERE id = ?",
        (
            add_days(now(), -created_days_ago),
            add_days(now(), -applied[0]) if applied else None,
            application.id,
        ),
    )
    return application.id


@pytest.fixture
def empty_ctx(tmp_path: Path) -> Ctx:
    _write_profile(tmp_path)
    return open_ctx(_config(tmp_path), actor="agent")


@pytest.fixture
def empty_trawl_ctx(tmp_path: Path) -> Ctx:
    _write_profile(tmp_path)
    store = Store(str(tmp_path / "data" / "jobsearch.db"))
    store.close()
    return open_ctx(_config(tmp_path), actor="agent")


@pytest.fixture
def seeded(tmp_path: Path) -> tuple[Ctx, list[str]]:
    _write_profile(tmp_path)
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    job_ids = _seed_jobs(tmp_path)
    ctx = open_ctx(_config(tmp_path), actor="agent")
    for job_id, spec in zip(job_ids, JOB_SPECS, strict=True):
        if spec["verdict"]:
            _add_match(ctx, job_id, spec["verdict"])
    return ctx, job_ids


@pytest.fixture
def pipeline_ctx(seeded: tuple[Ctx, list[str]]) -> tuple[Ctx, dict[str, int]]:
    ctx, job_ids = seeded
    ids = {
        # draft 2d -> applied 3d -> interview (still, 5d)
        "interview": _application(ctx, job_ids[0], 10, [("applied", 8), ("interview", 5)]),
        # draft 1d -> applied (still, 3d)
        "applied": _application(ctx, job_ids[1], 4, [("applied", 3)]),
        # draft only, 1d
        "draft": _application(ctx, job_ids[2], 1, []),
        # draft 0d -> applied 6d -> rejected (still, 6d)
        "rejected": _application(ctx, job_ids[3], 12, [("applied", 12), ("rejected", 6)]),
    }
    return ctx, ids


def test_jobs_insight_buckets_and_verdicts(seeded: tuple[Ctx, list[str]]) -> None:
    ctx, job_ids = seeded
    _add_match(ctx, "gone-job", "reject")

    result = insights.jobs_insight(ctx)

    assert result["total_open"] == 9
    assert result["scored"] == 8
    assert len(result["buckets"]) == 10
    assert [(bucket["from"], bucket["to"]) for bucket in result["buckets"]] == [
        (0, 9),
        (10, 19),
        (20, 29),
        (30, 39),
        (40, 49),
        (50, 59),
        (60, 69),
        (70, 79),
        (80, 89),
        (90, 100),
    ]
    assert [bucket["count"] for bucket in result["buckets"]] == [1, 1, 0, 0, 0, 0, 1, 1, 1, 3]
    assert {index: bucket["shortlist"] for index, bucket in enumerate(result["buckets"]) if bucket["shortlist"]} == {
        9: 2
    }
    assert {index: bucket["reject"] for index, bucket in enumerate(result["buckets"]) if bucket["reject"]} == {
        6: 1,
        8: 1,
    }
    assert result["verdicts"] == {"shortlist": 2, "later": 1, "reject": 2, "unrated": 4}
    assert sum(result["verdicts"].values()) == result["total_open"]


def test_market_weeks_countries_remote_share(seeded: tuple[Ctx, list[str]]) -> None:
    ctx, _ = seeded

    result = insights.market(ctx)

    expected_starts = [(_monday() - timedelta(weeks=offset)).isoformat() for offset in range(7, -1, -1)]
    assert [item["week"] for item in result["weeks"]] == expected_starts
    assert all(date.fromisoformat(item["week"]).weekday() == 0 for item in result["weeks"])
    # j5 has no scraped_at, so it counts in the week of its first run (now)
    assert [item["new"] for item in result["weeks"]] == [1, 0, 0, 0, 1, 2, 2, 2]
    assert [item["closed"] for item in result["weeks"]] == [0, 0, 0, 0, 0, 0, 1, 0]
    assert result["countries"] == [
        {"value": "Germany", "count": 4},
        {"value": "USA", "count": 3},
        {"value": "France", "count": 1},
    ]
    assert result["remote_share"] == 0.625


def test_market_posted_weeks_remote_mix_and_companies(seeded: tuple[Ctx, list[str]]) -> None:
    ctx, job_ids = seeded
    ctx.conn.execute("UPDATE jobs SET posted_at = ? WHERE dedup_hash = ?", (_week_stamp(0), job_ids[0]))
    ctx.conn.execute("UPDATE jobs SET posted_at = ? WHERE dedup_hash = ?", (_week_stamp(2, 3), job_ids[1]))
    ctx.conn.execute("UPDATE jobs SET posted_at = ? WHERE dedup_hash = ?", (_week_stamp(20), job_ids[2]))
    ctx.conn.execute("UPDATE jobs SET company = 'Acme' WHERE dedup_hash IN (?, ?)", (job_ids[0], job_ids[1]))
    ctx.conn.commit()

    result = insights.market(ctx)

    # a posting older than the window is left out
    assert [item["posted"] for item in result["weeks"]] == [0, 0, 0, 0, 0, 1, 0, 1]
    mix = result["remote_mix"]
    assert set(mix) == {"fully_remote", "hybrid", "onsite", "unknown"}
    assert sum(mix.values()) == result["total_open"]
    assert mix["fully_remote"] / (result["total_open"] - mix["unknown"]) == result["remote_share"]
    assert result["companies"][0] == {"company": "Acme", "count": 2}


def test_market_skills_and_resume_match(seeded: tuple[Ctx, list[str]]) -> None:
    ctx, _ = seeded

    skills = insights.market(ctx)["skills"]

    assert skills == [
        {"skill": "Python", "jobs": 4, "share": 0.4444, "in_resume": True},
        {"skill": "Docker", "jobs": 2, "share": 0.2222, "in_resume": False},
        {"skill": "PostgreSQL", "jobs": 2, "share": 0.2222, "in_resume": True},
        {"skill": "Rust", "jobs": 2, "share": 0.2222, "in_resume": False},
        {"skill": "Go", "jobs": 1, "share": 0.1111, "in_resume": False},
    ]


def test_market_skill_click_lists_the_same_jobs(seeded: tuple[Ctx, list[str]]) -> None:
    ctx, _ = seeded
    skills = {item["skill"]: item["jobs"] for item in insights.market(ctx)["skills"]}

    for skill in ("Python", "PostgreSQL", "Go"):
        assert services.jobs_list(ctx, skill=skill)["total"] == skills[skill]


def test_market_salary_percentiles_and_missing(seeded: tuple[Ctx, list[str]]) -> None:
    ctx, _ = seeded

    result = insights.market(ctx)

    # EUR midpoints 70000, 80000, 60000; USD has only two rows and is dropped
    assert result["salary"] == [{"currency": "EUR", "count": 3, "p25": 65000, "p50": 70000, "p75": 75000}]
    assert result["salary_missing"] == 4


def test_market_weeks_argument_is_clamped(seeded: tuple[Ctx, list[str]]) -> None:
    ctx, _ = seeded

    three = insights.market(ctx, weeks=3)
    assert [item["new"] for item in three["weeks"]] == [2, 2, 2]
    assert len(insights.market(ctx, weeks=0)["weeks"]) == 1
    assert len(insights.market(ctx, weeks=500)["weeks"]) == 52
    with pytest.raises(InvalidInput):
        insights.market(ctx, weeks="x")  # type: ignore[arg-type]


def test_market_resume_missing_means_nothing_matches(seeded: tuple[Ctx, list[str]]) -> None:
    ctx, _ = seeded
    (ctx.cfg.root / "config" / "resume.md").unlink()

    skills = insights.market(ctx)["skills"]

    assert skills[0]["skill"] == "Python"
    assert not any(item["in_resume"] for item in skills)


def test_pipeline_stage_counts_and_median_days(pipeline_ctx: tuple[Ctx, dict[str, int]]) -> None:
    ctx, _ = pipeline_ctx

    result = insights.pipeline_insight(ctx)

    stages = {item["status"]: item for item in result["stages"]}
    assert [item["status"] for item in result["stages"]] == STATUS_ORDER
    assert {name: item["count"] for name, item in stages.items() if item["count"]} == {
        "draft": 1,
        "applied": 1,
        "interview": 1,
        "rejected": 1,
    }
    # draft spent 2, 1, 1 and 0 days
    assert stages["draft"]["median_days"] == 1.0
    # applied spent 3 (interview app), 3 (still applied) and 6 (rejected app) days
    assert stages["applied"]["median_days"] == 3.0
    assert stages["interview"]["median_days"] == 5.0
    assert stages["rejected"]["median_days"] == 6.0
    assert stages["screening"]["median_days"] is None
    assert stages["ghosted"]["median_days"] is None


def test_pipeline_reply_rate_and_weekly(pipeline_ctx: tuple[Ctx, dict[str, int]]) -> None:
    ctx, _ = pipeline_ctx

    result = insights.pipeline_insight(ctx)

    # the draft-only application never applied; interview and rejected got an answer
    assert result["applied"] == 3
    assert result["replied"] == 2
    assert result["reply_rate"] == 0.6667
    expected = Counter(_monday(days).isoformat() for days in (8, 3, 12))
    weekly = {item["week"]: item["applied"] for item in result["weekly"]}
    assert len(weekly) == 8
    assert weekly == {
        (_monday() - timedelta(weeks=offset)).isoformat(): expected.get(
            (_monday() - timedelta(weeks=offset)).isoformat(), 0
        )
        for offset in range(7, -1, -1)
    }
    assert sum(weekly.values()) == 3


def test_agent_activity_days_kinds_and_queue(pipeline_ctx: tuple[Ctx, dict[str, int]]) -> None:
    ctx, ids = pipeline_ctx
    job_ids = [item["job_id"] for item in db.rows(ctx.conn.execute("SELECT job_id FROM applications ORDER BY id"))]
    _add_task(ctx, "prep", "done", 0, f"application:{ids['interview']}:interview")
    _add_task(ctx, "prep", "failed", 0, f"application:{ids['applied']}:auto")
    _add_task(ctx, "evaluate", "queued", 0, f"match:{job_ids[0]}")
    _add_task(ctx, "tailor", "done", 0, f"job:{job_ids[1]}:resume")
    _add_task(ctx, "trawl_run", "done", 3, "trawl")
    _add_task(ctx, "evaluate_batch", "failed", 5, "run:1")
    _add_task(ctx, "trawl_run", "done", 30, "trawl")
    ctx.conn.execute("UPDATE applications SET next_action_at = ? WHERE id = ?", (add_days(today(), -1), ids["applied"]))
    # a never-edited draft document counts; a document the user edited, one on an applied job, and old versions do not
    all_job_ids = [
        item["dedup_hash"] for item in db.rows(ctx.conn.execute("SELECT dedup_hash FROM jobs ORDER BY title"))
    ]
    unapplied = [job for job in all_job_ids if job not in job_ids]
    _add_document(ctx, job_ids[2], "resume", 1, "generated")
    _add_document(ctx, unapplied[0], "resume", 1, "generated")
    _add_document(ctx, unapplied[1], "resume", 1, "generated")
    _add_document(ctx, unapplied[1], "resume", 2, "edited")
    _add_document(ctx, job_ids[0], "resume", 1, "generated")

    result = insights.agent_activity(ctx)

    assert len(result["days"]) == 14
    assert result["days"][-1] == {"day": today(), "done": 2, "failed": 1, "other": 1}
    assert result["days"][-1 - 3]["done"] == 1
    assert result["days"][-1 - 5]["failed"] == 1
    assert [day["day"] for day in result["days"]] == sorted(day["day"] for day in result["days"])
    assert sum(day["done"] + day["failed"] + day["other"] for day in result["days"]) == 6
    assert result["by_kind"] == [
        {"kind": "prep", "count": 2, "failed": 1},
        {"kind": "evaluate", "count": 1, "failed": 0},
        {"kind": "evaluate_batch", "count": 1, "failed": 1},
        {"kind": "tailor", "count": 1, "failed": 0},
        {"kind": "trawl_run", "count": 1, "failed": 0},
    ]
    assert result["queue"] == {"drafts": 1, "documents": 2, "followups_due": 1, "failed_tasks": 1}

    wide = insights.agent_activity(ctx, days=60)
    assert len(wide["days"]) == 60
    assert {item["kind"]: item["count"] for item in wide["by_kind"]}["trawl_run"] == 2
    assert len(insights.agent_activity(ctx, days=500)["days"]) == 90


def test_agent_activity_recent_merges_tasks_and_events(pipeline_ctx: tuple[Ctx, dict[str, int]]) -> None:
    ctx, ids = pipeline_ctx
    job_ids = [item["job_id"] for item in db.rows(ctx.conn.execute("SELECT job_id FROM applications ORDER BY id"))]
    failed = _add_task(ctx, "prep", "failed", 0, f"application:{ids['applied']}:auto")
    tailor = _add_task(ctx, "tailor", "done", 0, f"job:{job_ids[1]}:resume")
    trawl_task = _add_task(ctx, "trawl_run", "done", 2, "trawl", actor="system")

    recent = insights.agent_activity(ctx)["recent"]

    assert len(recent) <= 30
    assert [entry["at"] for entry in recent] == sorted((entry["at"] for entry in recent), reverse=True)
    by_title = {entry["title"]: entry for entry in recent}
    assert by_title[f"Prep · application:{ids['applied']}:auto"] == {
        "at": by_title[f"Prep · application:{ids['applied']}:auto"]["at"],
        "actor": "agent",
        "kind": "prep",
        "title": f"Prep · application:{ids['applied']}:auto",
        "status": "failed",
        "ref": {"kind": "application", "id": ids["applied"]},
    }
    assert by_title[f"Tailor · job:{job_ids[1]}:resume"]["ref"] == {"kind": "job", "id": job_ids[1]}
    assert by_title["Trawl run · trawl"]["ref"] == {"kind": "task", "id": trawl_task}
    assert by_title["Trawl run · trawl"]["actor"] == "system"
    event = by_title["Status: applied → interview · Engineer 0"]
    assert event["actor"] == "you"
    assert event["kind"] == "status_change"
    assert event["status"] is None
    assert event["ref"] == {"kind": "application", "id": ids["interview"]}
    assert failed != tailor


def test_recent_is_capped_at_thirty(seeded: tuple[Ctx, list[str]]) -> None:
    ctx, _ = seeded
    for index in range(40):
        _add_task(ctx, "evaluate", "done", 0, f"match:{index}")

    assert len(insights.agent_activity(ctx)["recent"]) == 30


def test_empty_database_without_trawl_tables(empty_ctx: Ctx) -> None:
    jobs = insights.jobs_insight(empty_ctx)
    assert jobs["total_open"] == 0
    assert jobs["scored"] == 0
    assert len(jobs["buckets"]) == 10
    assert all(bucket["count"] == bucket["shortlist"] == bucket["reject"] == 0 for bucket in jobs["buckets"])
    assert jobs["verdicts"] == {"shortlist": 0, "later": 0, "reject": 0, "unrated": 0}

    market = insights.market(empty_ctx)
    assert len(market["weeks"]) == 8
    assert all(item["new"] == 0 and item["closed"] == 0 for item in market["weeks"])
    assert market["countries"] == []
    assert market["remote_share"] is None
    assert market["skills"] == []
    assert market["salary"] == []
    assert market["salary_missing"] == 0

    _assert_empty_pipeline(insights.pipeline_insight(empty_ctx))
    _assert_empty_agent(insights.agent_activity(empty_ctx))


def test_empty_database_with_trawl_tables(empty_trawl_ctx: Ctx) -> None:
    assert insights.jobs_insight(empty_trawl_ctx)["total_open"] == 0
    market = insights.market(empty_trawl_ctx, weeks=4)
    assert [item["new"] for item in market["weeks"]] == [0, 0, 0, 0]
    assert market["remote_share"] is None
    assert market["skills"] == []
    assert market["salary_missing"] == 0
    _assert_empty_pipeline(insights.pipeline_insight(empty_trawl_ctx))
    _assert_empty_agent(insights.agent_activity(empty_trawl_ctx, days=3))


def _assert_empty_pipeline(result: dict[str, Any]) -> None:
    assert [item["status"] for item in result["stages"]] == STATUS_ORDER
    assert all(item["count"] == 0 and item["median_days"] is None for item in result["stages"])
    assert result["applied"] == 0
    assert result["replied"] == 0
    assert result["reply_rate"] is None
    assert len(result["weekly"]) == 8
    assert all(item["applied"] == 0 for item in result["weekly"])


def _assert_empty_agent(result: dict[str, Any]) -> None:
    assert result["days"]
    assert all(day["done"] == day["failed"] == day["other"] == 0 for day in result["days"])
    assert result["days"][-1]["day"] == today()
    assert result["by_kind"] == []
    assert result["recent"] == []
    assert result["queue"] == {"drafts": 0, "documents": 0, "followups_due": 0, "failed_tasks": 0}


def test_http_routes_and_mcp_tools_return_the_same_data(pipeline_ctx: tuple[Ctx, dict[str, int]]) -> None:
    ctx, _ = pipeline_ctx
    routes = {(method, pattern.pattern): handler for method, pattern, handler in server.ROUTES}

    status, payload = routes[("GET", "/api/insights")](ctx, re.match("", ""), {}, {})
    assert status == 200
    assert set(payload) == {"jobs", "pipeline"}
    assert payload["jobs"]["total_open"] == 9
    assert payload["pipeline"]["applied"] == 3

    status, payload = routes[("GET", "/api/market")](ctx, re.match("", ""), {"weeks": "3"}, {})
    assert status == 200
    assert len(payload["weeks"]) == 3
    with pytest.raises(InvalidInput):
        routes[("GET", "/api/market")](ctx, re.match("", ""), {"weeks": "abc"}, {})

    status, payload = routes[("GET", "/api/agent")](ctx, re.match("", ""), {"days": "5"}, {})
    assert status == 200
    assert len(payload["days"]) == 5

    tools = build_tools(ctx.cfg)
    assert {"os_market", "os_insights", "os_agent_activity"} <= set(tools)
    assert len(tools["os_market"].fn(weeks=2)["weeks"]) == 2
    assert tools["os_insights"].fn()["jobs"]["verdicts"]["shortlist"] == 2
    assert len(tools["os_agent_activity"].fn(days=4)["days"]) == 4


def test_status_history_clamps_negative_durations() -> None:
    end = parse("2026-01-10T00:00:00Z")
    application = {"status": "applied", "created_at": "2026-01-05T00:00:00Z"}
    changes = [{"at": "2026-01-03T00:00:00Z", "data": {"from": "draft", "to": "applied"}}]

    visited, durations = insights._status_history(application, changes, end)

    assert visited == {"draft", "applied"}
    assert durations["draft"] == 0.0
    assert durations["applied"] == pytest.approx((end - datetime.fromisoformat("2026-01-03T00:00:00+00:00")).days)
