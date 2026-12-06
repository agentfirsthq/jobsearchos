import json
import sqlite3

import pytest
from jso_core.db import connect
from jso_core.llm import FakeLLM, LLMError
from jso_core.profile import Contact, Filters, Profile
from jso_core.records import JobRecord, Salary
from jso_hunt.prep import build_prep, latest_prep, list_prep
from jso_hunt.store import add_event, list_events, migrate

STAMP = "2026-01-01T00:00:00Z"

ABOUT = """## Stories

### Migration story
Moved billing to a new provider without downtime.

### Team story
Led a team of five engineers.
"""

RESUME = "Backend engineer with ten years of experience."


@pytest.fixture
def conn():
    connection = connect(":memory:")
    migrate(connection)
    yield connection
    connection.close()


def _app(connection: sqlite3.Connection, job_id: str = "job-1") -> int:
    cur = connection.execute(
        """
        INSERT INTO applications (job_id, title, company, status, channel, document_ids_json,
                                  created_at, updated_at)
        VALUES (?, 'Backend Engineer', 'Acme', 'applied', 'site', ?, ?, ?)
        """,
        (job_id, json.dumps([]), STAMP, STAMP),
    )
    return int(cur.lastrowid)


def _job() -> JobRecord:
    return JobRecord(
        job_id="job-1",
        title="Backend Engineer",
        company="Acme",
        url="https://example.com/job",
        description="Build Go services. On-call rotation.",
        location="Berlin",
        remote_type="hybrid",
        country="DE",
        salary=Salary(min=80000, max=100000, currency="EUR"),
        posted_at="2026-01-01",
        source="site",
        open=True,
    )


def _profile() -> Profile:
    return Profile(
        about_md=ABOUT,
        resume_md=RESUME,
        filters=Filters(),
        contact=Contact(name="Ada"),
        hash="hash",
    )


def _questions(count: int) -> list[dict[str, str]]:
    return [
        {"q": f"Question {index}?", "why": "posting line", "answer_hint": "use a resume fact"} for index in range(count)
    ]


def _pack(
    questions: int = 9,
    story_map: list[dict[str, str]] | None = None,
    red_flags: list[str] | None = None,
) -> dict:
    return {
        "company_brief": "Acme builds payments tools.",
        "role_summary": "- Go services\n- On-call",
        "pitch": "I am a backend engineer.",
        "likely_questions": _questions(questions),
        "story_map": story_map
        if story_map is not None
        else [{"requirement": "Go services", "story": "Migration story"}],
        "questions_to_ask": ["How is on-call handled?"],
        "red_flags": red_flags if red_flags is not None else ["On-call rotation is not described."],
    }


def test_pack_md_uses_fixed_section_order(conn: sqlite3.Connection) -> None:
    app_id = _app(conn)
    llm = FakeLLM([_pack()])

    prep, _ = build_prep(conn, app_id, _job(), _profile(), llm, "screening")

    headings = [
        "## Company",
        "## Role",
        "## Pitch",
        "## Likely questions",
        "## Stories to use",
        "## Questions to ask",
        "## Red flags",
    ]
    positions = [prep.pack_md.index(heading) for heading in headings]
    assert positions == sorted(positions)
    assert "1. Question 0?" in prep.pack_md
    assert "*Why:*" in prep.pack_md
    assert "*Hint:*" in prep.pack_md


def test_missing_red_flags_omits_section(conn: sqlite3.Connection) -> None:
    app_id = _app(conn)
    llm = FakeLLM([_pack(red_flags=[])])

    prep, _ = build_prep(conn, app_id, _job(), _profile(), llm, "final")

    assert "## Red flags" not in prep.pack_md


def test_unknown_story_is_dropped(conn: sqlite3.Connection) -> None:
    app_id = _app(conn)
    llm = FakeLLM(
        [
            _pack(
                story_map=[
                    {"requirement": "Go services", "story": "Migration story"},
                    {"requirement": "Leadership", "story": "Ghost story"},
                ]
            )
        ]
    )

    prep, _ = build_prep(conn, app_id, _job(), _profile(), llm, "interview")

    assert prep.pack["story_map"] == [{"requirement": "Go services", "story": "Migration story"}]
    assert "Ghost story" not in prep.pack_md


def test_too_few_questions_retries_then_raises(conn: sqlite3.Connection) -> None:
    app_id = _app(conn)
    llm = FakeLLM([_pack(questions=3), _pack(questions=4)])

    with pytest.raises(LLMError):
        build_prep(conn, app_id, _job(), _profile(), llm, "screening")

    assert len(llm.calls) == 2


def test_timeline_notes_reach_the_user_prompt(conn: sqlite3.Connection) -> None:
    app_id = _app(conn)
    add_event(conn, app_id, "note", "you", {"text": "recruiter said the team uses Go"})
    llm = FakeLLM([_pack()])

    build_prep(conn, app_id, _job(), _profile(), llm, "screening")

    assert "recruiter said the team uses Go" in llm.calls[0][1]


def test_build_stores_pack_timeline_and_event(conn: sqlite3.Connection) -> None:
    app_id = _app(conn)
    llm = FakeLLM([_pack()])

    prep, events = build_prep(conn, app_id, _job(), _profile(), llm, "screening", actor="you")

    assert prep.id > 0
    assert latest_prep(conn, app_id) == prep
    assert latest_prep(conn, app_id, "screening") == prep
    assert latest_prep(conn, app_id, "final") is None
    assert list_prep(conn, app_id) == [prep]

    timeline = list_events(conn, app_id)
    assert timeline[-1].type == "prep_created"
    assert timeline[-1].data == {"prep_id": prep.id, "stage": "screening"}

    assert [event.kind for event in events] == ["hunt.prep_created"]
    assert events[0].subject == f"application:{app_id}"
    assert events[0].data == {"application_id": app_id, "prep_id": prep.id, "stage": "screening"}


def test_extra_questions_are_cut_to_fifteen(conn: sqlite3.Connection) -> None:
    app_id = _app(conn)
    llm = FakeLLM([_pack(questions=20)])

    prep, _ = build_prep(conn, app_id, _job(), _profile(), llm, "screening")

    assert len(prep.pack["likely_questions"]) == 15


def test_job_block_formats_salary_like_match(conn: sqlite3.Connection) -> None:
    app_id = _app(conn)
    llm = FakeLLM([_pack()])

    build_prep(conn, app_id, _job(), _profile(), llm, "screening")

    assert "Salary: 80000–100000 EUR" in llm.calls[0][1]
