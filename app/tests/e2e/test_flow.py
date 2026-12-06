"""End-to-end test of the whole user story through the public application API."""

from __future__ import annotations

from pathlib import Path

import pytest
from jobsearchos import notify, services, wiring
from jobsearchos.adapters import trawl
from jobsearchos.bootstrap import init_project, open_ctx
from jobsearchos.config import Config, DigestCfg, HuntCfg, MatchCfg, ServerCfg, TrawlCfg
from jobsearchos.tasks import run_next
from jobtrawl.models import NormalizedJob
from jobtrawl.store import Store
from jso_core.clock import add_days, now, today
from jso_core.llm import FakeLLM

JOB_COUNT = 6
SALARY_MIN = 70000
SALARY_MAX = 90000
SALARY_CURRENCY = "EUR"
COUNTRY = "Germany"
SHORTLIST_COUNT = 4
TAILORED_RESUME = "# Resume\n\nBackend engineer tailored to this role.\n"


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


def _scaffold(root: Path) -> None:
    config_dir = root / "config"
    config_dir.mkdir(parents=True)
    (config_dir / "config.example.yaml").write_text("data_dir: data\n", encoding="utf-8")
    (config_dir / "profile.example.md").write_text("# About\n", encoding="utf-8")
    (config_dir / "resume.example.md").write_text("# Resume\n", encoding="utf-8")
    (config_dir / "profile.example.yaml").write_text("filters:\n  roles: []\n", encoding="utf-8")


def _write_profile(root: Path) -> None:
    config_dir = root / "config"
    (config_dir / "profile.md").write_text("# About\n\nEngineer.\n", encoding="utf-8")
    (config_dir / "resume.md").write_text("# Resume\n\nPython, Postgres.\n", encoding="utf-8")
    (config_dir / "profile.yaml").write_text("filters:\n  roles: []\n", encoding="utf-8")


def _seed_jobs(root: Path) -> tuple[list[str], int]:
    jobs = [
        NormalizedJob(
            external_id=f"a{index}",
            source="ats",
            title=f"Python Engineer {index}",
            company="Acme",
            url=f"https://example.com/a{index}",
            description="Build backend services in Python.",
            location="Berlin",
            country=COUNTRY,
            salary_min=SALARY_MIN,
            salary_max=SALARY_MAX,
            salary_currency=SALARY_CURRENCY,
        )
        for index in range(JOB_COUNT)
    ]
    store = Store(str(root / "data" / "jobsearch.db"))
    try:
        run_id = store.start_run()
        store.upsert_many(jobs, run_id=run_id)
        for rank, job in enumerate(jobs):
            store.conn.execute(
                "UPDATE jobs SET score = ? WHERE dedup_hash = ?",
                (2 * JOB_COUNT - rank, job.dedup_hash),
            )
        store.conn.commit()
        store.finish_run(run_id, seen=len(jobs), new=len(jobs), gone=0)
    finally:
        store.close()
    return [job.dedup_hash for job in jobs], run_id


def _evaluation_replies() -> list[dict]:
    return [{"score": score, "summary": f"score {score}"} for score in (5, 5, 4, 4, 3, 2)]


def _prep_pack() -> dict:
    return {
        "company_brief": "Acme builds payments tools.",
        "role_summary": "- Go services\n- On-call",
        "pitch": "I am a backend engineer.",
        "likely_questions": [
            {"q": f"Question {index}?", "why": "posting line", "answer_hint": "use a resume fact"} for index in range(9)
        ],
        "story_map": [],
        "questions_to_ask": ["How is on-call handled?"],
        "red_flags": [],
    }


def test_full_user_story(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(notify, "send_telegram", lambda text: True)

    _scaffold(tmp_path)
    created = init_project(tmp_path)
    assert tmp_path / "config" / "config.yaml" in created
    _write_profile(tmp_path)
    job_ids, run_id = _seed_jobs(tmp_path)

    ctx = open_ctx(_config(tmp_path))
    ctx._llm = FakeLLM([*_evaluation_replies(), TAILORED_RESUME, _prep_pack()])
    try:
        wiring.dispatch(
            ctx,
            trawl.run_events({"ok": True, "run_id": run_id, "new": JOB_COUNT, "gone": 0, "closed": []}),
        )
        while run_next(ctx) is not None:
            pass

        shortlist = services.shortlist(ctx)
        assert shortlist["total"] == SHORTLIST_COUNT
        assert {item["job_id"] for item in shortlist["items"]} == set(job_ids[:SHORTLIST_COUNT])

        job_id = job_ids[0]
        document = services.tailor(ctx, job_id, "resume")
        application = services.apply(ctx, job_id, status="applied")
        app_id = int(application["id"])

        assert list(application["document_ids"]) == [document["id"]]
        assert application["next_action_at"] == add_days(today(), 7)

        services.update_application(ctx, app_id, status="interview")
        while run_next(ctx) is not None:
            pass

        detail = services.application_detail(ctx, app_id)
        assert len(detail["prep"]) == 1
        assert detail["prep"][0]["stage"] == "interview"
        kinds = [entry["kind"] for entry in sorted(detail["timeline"], key=lambda entry: entry["at"])]
        assert kinds == ["found", "evaluated", "document", "created", "status_change", "prep_created"]
        status_before_close = str(detail["application"]["status"])

        ctx.conn.execute("UPDATE jobs SET closed_at = ? WHERE dedup_hash = ?", (now(), job_id))
        ctx.conn.commit()
        wiring.dispatch(
            ctx,
            trawl.run_events({"run_id": run_id, "new": 0, "gone": 1, "closed": [job_id]}),
        )

        after_close = services.application_detail(ctx, app_id)
        assert after_close["application"]["status"] == status_before_close
        assert after_close["application"]["posting_closed_at"] is not None
        assert (
            ctx.conn.execute(
                "SELECT COUNT(*) FROM events WHERE application_id = ? AND type = 'posting_closed'", (app_id,)
            ).fetchone()[0]
            == 1
        )

        services.update_application(ctx, app_id, status="offer")
        services.save_offer(ctx, app_id, base=80000, currency=SALARY_CURRENCY)
        comparison = services.compare_offers(ctx)

        assert len(comparison) == 1
        offer = comparison[0]
        assert offer["application_id"] == app_id
        assert offer["base"] == 80000
        assert offer["market"]["n"] == JOB_COUNT
        assert offer["market"]["p50"] == (SALARY_MIN + SALARY_MAX) // 2
        assert offer["vs_p50_pct"] == 0.0
    finally:
        ctx.conn.close()
