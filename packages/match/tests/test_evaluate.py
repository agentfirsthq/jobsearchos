from __future__ import annotations

import sqlite3

import jso_match as ev
import pytest
from jso_core import db
from jso_core.errors import InvalidInput
from jso_core.llm import FakeLLM, LLMError
from jso_core.profile import Contact, Filters, Profile
from jso_core.records import JobRecord, Salary
from jso_match import schema, store


def connect() -> sqlite3.Connection:
    conn = db.connect(":memory:")
    schema.migrate(conn)
    return conn


def make_job(**overrides) -> JobRecord:
    data = {
        "job_id": "j1",
        "title": "Senior Python Engineer",
        "company": "Acme",
        "url": "https://example.test/j1",
        "description": "Build backend services in Python.",
        "location": "Berlin",
        "remote_type": "fully_remote",
        "country": "Germany",
        "salary": Salary(min=70000, max=90000, currency="EUR"),
        "posted_at": None,
        "source": "test",
        "open": True,
    }
    data.update(overrides)
    return JobRecord(**data)


def make_profile(*, filters: Filters | None = None, hash: str = "hash-1") -> Profile:
    return Profile(
        about_md="# About\n\nSenior software engineer.",
        resume_md="# Resume\n\nPython, Go, Postgres.",
        filters=filters or Filters(),
        contact=Contact(),
        hash=hash,
    )


def make_match(job_id: str = "j1", **overrides) -> store.Match:
    data = {
        "job_id": job_id,
        "title": "Senior Python Engineer",
        "company": "Acme",
        "score": 4,
        "verdict": "shortlist",
        "stage": "llm",
        "reasons": store.Reasons(dimensions={"role": 5}, summary="good fit"),
        "profile_hash": "hash-1",
        "model": "fake",
        "decided_by": "system",
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
    }
    data.update(overrides)
    return store.Match(**data)


REPLY = {
    "score": 4,
    "dimensions": {
        "role": 5,
        "seniority": 4,
        "stack": 4,
        "location": 5,
        "salary": 3,
        "company": 3,
        "unknown": 5,
    },
    "pros": ["a", " b ", "c", "d", "e"],
    "cons": ["x"],
    "summary": " good ",
    "keywords": [f"k{i}" for i in range(20)],
}


def test_filter_reject_makes_no_llm_call() -> None:
    conn = connect()
    llm = FakeLLM([])

    match, events = ev.evaluate(conn, make_job(open=False), make_profile(), llm)

    assert llm.calls == []
    assert match.stage == "filter"
    assert match.score is None
    assert match.verdict == "reject"
    assert match.model is None
    assert match.reasons.failed_filters == ("closed",)
    assert store.get_match(conn, "j1") == match
    assert [event.kind for event in events] == ["match.evaluated"]
    assert events[0].data == {"job_id": "j1", "score": None, "verdict": "reject"}


def test_llm_reply_is_stored_with_verdict_mapping() -> None:
    conn = connect()
    llm = FakeLLM([REPLY])

    match, events = ev.evaluate(conn, make_job(), make_profile(), llm)

    assert len(llm.calls) == 1
    assert match.stage == "llm"
    assert match.score == 4
    assert match.verdict == "shortlist"
    assert match.model == "fake"
    assert match.reasons.dimensions == {
        "role": 5,
        "seniority": 4,
        "stack": 4,
        "location": 5,
        "salary": 3,
        "company": 3,
    }
    assert match.reasons.pros == ("a", "b", "c", "d")
    assert match.reasons.summary == "good"
    assert len(match.reasons.keywords) == 15
    assert store.get_match(conn, "j1") == match
    assert events[0].data == {"job_id": "j1", "score": 4, "verdict": "shortlist"}


def test_prompt_carries_candidate_job_and_filters() -> None:
    conn = connect()
    llm = FakeLLM([REPLY])
    profile = make_profile(filters=Filters(min_salary=80000))

    ev.evaluate(conn, make_job(), profile, llm)

    system, user = llm.calls[0]
    assert profile.about_md in system
    assert profile.resume_md in system
    assert "min_salary: 80000" in system
    assert "Return only this JSON object, no prose, no fences" in system
    assert "Title: Senior Python Engineer" in user
    assert "Company: Acme" in user
    assert "Salary: 70000–90000 EUR" in user


def test_salary_not_posted_and_description_cut_at_paragraph() -> None:
    conn = connect()
    llm = FakeLLM([REPLY])
    description = "a" * 5000 + "\n\n" + "b" * 3000

    ev.evaluate(
        conn,
        make_job(salary=Salary(), description=description),
        make_profile(),
        llm,
    )

    user = llm.calls[0][1]
    assert "Salary: not posted" in user
    assert "a" * 5000 in user
    assert "b" * 3000 not in user


def test_float_score_is_rounded() -> None:
    conn = connect()
    llm = FakeLLM([{**REPLY, "score": 4.6}])

    match, _ = ev.evaluate(conn, make_job(), make_profile(), llm)

    assert match.score == 5
    assert match.verdict == "shortlist"


def test_garbage_score_raises_llm_error() -> None:
    conn = connect()
    llm = FakeLLM([{"score": "high"}])

    with pytest.raises(LLMError):
        ev.evaluate(conn, make_job(), make_profile(), llm)

    assert store.get_match(conn, "j1") is None


def test_garbage_score_is_counted_as_failed() -> None:
    conn = connect()
    llm = FakeLLM([{"score": "high"}])

    stats, events = ev.evaluate_many(conn, [make_job()], make_profile(), llm)

    assert stats.failed == 1
    assert stats.evaluated == 0
    assert events == []
    assert store.get_match(conn, "j1") is None


def test_failed_job_does_not_stop_the_batch() -> None:
    conn = connect()
    llm = FakeLLM([{"score": "high"}, REPLY])

    stats, _ = ev.evaluate_many(conn, [make_job(), make_job(job_id="j2")], make_profile(), llm)

    assert stats.failed == 1
    assert stats.evaluated == 1
    assert store.get_match(conn, "j1") is None
    assert store.get_match(conn, "j2") is not None


def test_non_stale_match_is_skipped() -> None:
    conn = connect()
    seeded = make_match(score=5)
    store.upsert_match(conn, seeded)
    llm = FakeLLM([])

    match, events = ev.evaluate(conn, make_job(), make_profile(), llm)

    assert llm.calls == []
    assert match == seeded
    assert events == []


def test_stale_match_is_re_evaluated() -> None:
    conn = connect()
    store.upsert_match(conn, make_match(score=2, verdict="reject", profile_hash="old"))
    llm = FakeLLM([REPLY])

    match, _ = ev.evaluate(conn, make_job(), make_profile(hash="hash-1"), llm)

    assert len(llm.calls) == 1
    assert match.score == 4
    assert match.verdict == "shortlist"
    assert match.profile_hash == "hash-1"


def test_manual_match_survives_force() -> None:
    conn = connect()
    manual = make_match(stage="manual", score=2, verdict="reject", decided_by="you")
    store.upsert_match(conn, manual)
    llm = FakeLLM([])

    match, events = ev.evaluate(conn, make_job(), make_profile(), llm, force=True)

    assert llm.calls == []
    assert match == manual
    assert events == []
    assert store.get_match(conn, "j1") == manual


def test_limit_counts_only_llm_calls() -> None:
    conn = connect()
    store.upsert_match(conn, make_match("skip"))
    jobs = [
        make_job(job_id="closed", open=False),
        make_job(job_id="skip"),
        make_job(job_id="first"),
        make_job(job_id="second"),
    ]
    llm = FakeLLM([REPLY])

    stats, events = ev.evaluate_many(conn, jobs, make_profile(), llm, limit=1)

    assert len(llm.calls) == 1
    assert stats.filtered == 1
    assert stats.skipped == 1
    assert stats.evaluated == 1
    assert stats.failed == 0
    assert store.get_match(conn, "first") is not None
    assert store.get_match(conn, "second") is None
    assert len(events) == 2


class ExhaustingLLM(FakeLLM):
    def chat_json(self, system: str, user: str, *, max_tokens: int = 500, temperature: float = 0.1) -> dict:
        reply = super().chat_json(system, user, max_tokens=max_tokens, temperature=temperature)
        self.exhausted = True
        return reply


def test_stopped_early_when_exhausted() -> None:
    conn = connect()
    llm = ExhaustingLLM([REPLY])

    stats, _ = ev.evaluate_many(conn, [make_job(job_id="a"), make_job(job_id="b")], make_profile(), llm)

    assert stats.evaluated == 1
    assert stats.stopped_early is True
    assert len(llm.calls) == 1
    assert store.get_match(conn, "b") is None


def test_set_verdict_on_existing_keeps_score_and_reasons() -> None:
    conn = connect()
    seeded = make_match(score=4, reasons=store.Reasons(dimensions={"role": 5}, pros=("great",), summary="fit"))
    store.upsert_match(conn, seeded)

    match, events = ev.set_verdict(conn, "j1", "later", actor="you", note="ask later", profile_hash="hash-1")

    assert match.stage == "manual"
    assert match.verdict == "later"
    assert match.score == 4
    assert match.reasons.dimensions == {"role": 5}
    assert match.reasons.pros == ("great",)
    assert match.reasons.note == "ask later"
    assert match.decided_by == "you"
    assert [event.kind for event in events] == ["match.evaluated"]


def test_set_verdict_creates_fresh_manual_match() -> None:
    conn = connect()

    match, _ = ev.set_verdict(
        conn,
        "new",
        "reject",
        actor="agent",
        title="Platform Engineer",
        company="Globex",
        note="not a fit",
        profile_hash="hash-1",
    )

    assert match.stage == "manual"
    assert match.score is None
    assert match.title == "Platform Engineer"
    assert match.company == "Globex"
    assert match.reasons.note == "not a fit"
    assert store.get_match(conn, "new") == match


def test_set_verdict_requires_title_for_fresh_match() -> None:
    conn = connect()

    with pytest.raises(InvalidInput):
        ev.set_verdict(conn, "new", "later", actor="you", profile_hash="hash-1")

    assert store.get_match(conn, "new") is None
