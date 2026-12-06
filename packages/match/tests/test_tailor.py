from __future__ import annotations

import sqlite3

import pytest
from jso_core import db
from jso_core.errors import InvalidInput
from jso_core.llm import FakeLLM
from jso_core.profile import Contact, Filters, Profile
from jso_core.records import JobRecord, Salary
from jso_match import schema, store
from jso_match.tailor import check_facts, save_edit, tailor

MASTER = """# Jane Doe

## Summary

Backend engineer with 8 years of experience.

## Experience

### Senior Engineer, Acme, 2022-2024

- Built Python services handling 4 million requests.

### Engineer, Beta, 2016-2019

- Shipped internal tooling.
"""

VALID_RESUME = """# Jane Doe

## Summary

Backend engineer for this role.

## Experience

### Senior Engineer, Acme, 2022-2024

- Built Python services handling 4 million requests.

### Engineer, Beta, 2016-2019

- Shipped internal tooling.
"""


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


def make_profile() -> Profile:
    return Profile(
        about_md="# About\n\nSenior software engineer.",
        resume_md=MASTER,
        filters=Filters(),
        contact=Contact(name="Jane Doe", email="jane@example.test"),
        hash="hash-1",
    )


def test_retry_after_invented_heading(tmp_path) -> None:
    conn = connect()
    invented = """# Jane Doe

## Experience

### Staff Engineer, Ghost Corp, 2023

- Did things.
"""
    llm = FakeLLM([invented, VALID_RESUME])

    document, events = tailor(conn, make_job(), make_profile(), llm, "resume", docs_dir=tmp_path)

    assert len(llm.calls) == 2
    assert document.source_md == VALID_RESUME.strip()
    assert document.origin == "generated"
    assert document.version == 1
    assert [event.kind for event in events] == ["match.document_created"]


def test_invented_number_fails_guard(tmp_path) -> None:
    conn = connect()
    invented = VALID_RESUME.replace(
        "- Built Python services handling 4 million requests.",
        "- Cut latency by 40% on Python services.",
    )
    llm = FakeLLM([invented, VALID_RESUME])

    document, _ = tailor(conn, make_job(), make_profile(), llm, "resume", docs_dir=tmp_path)

    assert len(llm.calls) == 2
    assert "40%" not in document.source_md


def test_guard_failure_twice_raises(tmp_path) -> None:
    conn = connect()
    invented = "# Jane Doe\n\n### Staff Engineer, Ghost Corp, 2023\n\n- Did things.\n"
    llm = FakeLLM([invented, invented])

    with pytest.raises(InvalidInput):
        tailor(conn, make_job(), make_profile(), llm, "resume", docs_dir=tmp_path)

    assert len(llm.calls) == 2
    assert store.list_documents(conn, job_id="j1")[0] == 0


def test_versions_increment(tmp_path) -> None:
    conn = connect()
    llm = FakeLLM([VALID_RESUME, VALID_RESUME])

    first, _ = tailor(conn, make_job(), make_profile(), llm, "resume", docs_dir=tmp_path)
    second, _ = tailor(conn, make_job(), make_profile(), llm, "resume", docs_dir=tmp_path)

    assert (first.version, second.version) == (1, 2)
    assert (tmp_path / "j1" / "resume-v1.md").exists()
    assert (tmp_path / "j1" / "resume-v2.md").exists()


def test_markdown_written_next_to_pdf(tmp_path) -> None:
    conn = connect()
    llm = FakeLLM([VALID_RESUME])

    document, _ = tailor(conn, make_job(), make_profile(), llm, "resume", docs_dir=tmp_path)

    path = tmp_path / "j1" / f"resume-v{document.version}.md"
    assert path.read_text(encoding="utf-8") == VALID_RESUME.strip()


def test_save_edit_skips_guard(tmp_path) -> None:
    conn = connect()
    llm = FakeLLM([VALID_RESUME])
    generated, _ = tailor(conn, make_job(), make_profile(), llm, "resume", docs_dir=tmp_path)

    edited_md = VALID_RESUME + "\n\n- Cut latency by 40%.\n"
    document, events = save_edit(conn, generated.id, edited_md, make_profile(), docs_dir=tmp_path)

    assert document.origin == "edited"
    assert document.version == 2
    assert document.source_md == edited_md
    assert [event.kind for event in events] == ["match.document_created"]
    assert (tmp_path / "j1" / "resume-v2.md").read_text(encoding="utf-8") == edited_md


def test_check_facts_accepts_master_facts() -> None:
    assert check_facts(VALID_RESUME, make_profile(), "resume") == []


def test_check_facts_flags_invented_heading_and_number() -> None:
    output = VALID_RESUME.replace("### Engineer, Beta, 2016-2019", "### Engineer, Gamma, 2018-2020").replace(
        "4 million", "40 million"
    )
    problems = check_facts(output, make_profile(), "resume")

    assert any("Gamma" in problem for problem in problems)
    assert any("Beta" in problem for problem in problems)
    assert any("40" in problem for problem in problems)


def test_check_facts_flags_number_hidden_inside_a_master_number() -> None:
    output = VALID_RESUME.replace("4 million", "20 million")

    problems = check_facts(output, make_profile(), "resume")

    assert problems == ["number not found in the master resume or about: 20"]
