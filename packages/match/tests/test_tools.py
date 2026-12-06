from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jso_core import db, mcp
from jso_core.llm import FakeLLM
from jso_core.profile import Contact, Filters, Profile
from jso_core.records import Event, JobRecord, Salary
from jso_match import schema
from jso_match.tools import MatchContext, tools

REPLY = {
    "score": 4,
    "dimensions": {"role": 5, "seniority": 4},
    "pros": ["Python backend work"],
    "cons": ["No salary posted"],
    "summary": "Strong fit.",
    "keywords": ["python", "backend"],
}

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


def make_job(**overrides: Any) -> JobRecord:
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


PROFILE = Profile(
    about_md="# About\n\nSenior software engineer.",
    resume_md=MASTER,
    filters=Filters(),
    contact=Contact(name="Jane Doe", email="jane@example.test"),
    hash="hash-1",
)


class Harness:
    def __init__(
        self,
        tmp_path: Path,
        jobs: list[JobRecord],
        replies: list[dict | str],
    ) -> None:
        self.path = tmp_path / "match.db"
        setup = db.connect(str(self.path))
        schema.migrate(setup)
        setup.close()
        self.jobs = {job.job_id: job for job in jobs}
        self.events: list[Event] = []
        self.llm = FakeLLM(replies)
        ctx = MatchContext(
            conn=lambda: db.connect(str(self.path)),
            get_job=self.jobs.get,
            get_profile=lambda: PROFILE,
            get_llm=lambda: self.llm,
            docs_dir=tmp_path,
            on_events=self.events.extend,
        )
        self.tools = {tool.name: tool for tool in tools(ctx)}

    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        msg = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        reply = mcp.handle(self.tools, msg, server_name="test", server_version="0.0.0")
        assert reply is not None
        return reply["result"]

    def payload(self, name: str, arguments: dict[str, Any]) -> Any:
        result = self.call(name, arguments)
        assert "isError" not in result
        return json.loads(result["content"][0]["text"])


def test_tool_names_and_schemas(tmp_path: Path) -> None:
    harness = Harness(tmp_path, [make_job()], [])
    assert set(harness.tools) == {
        "match_evaluate",
        "match_shortlist",
        "match_set_verdict",
        "match_tailor",
        "match_documents",
    }
    for tool in harness.tools.values():
        schema_dict = tool.schema()
        assert schema_dict["type"] == "object"
        assert schema_dict["additionalProperties"] is False


def test_evaluate_returns_match_and_emits_event(tmp_path: Path) -> None:
    harness = Harness(tmp_path, [make_job()], [REPLY])

    payload = harness.payload("match_evaluate", {"job_id": "j1"})

    assert payload["job_id"] == "j1"
    assert payload["score"] == 4
    assert payload["verdict"] == "shortlist"
    assert payload["decided_by"] == "agent"
    assert payload["reasons"]["summary"] == "Strong fit."
    assert len(harness.events) == 1
    event = harness.events[0]
    assert event.kind == "match.evaluated"
    assert event.actor == "agent"
    assert event.data == {"job_id": "j1", "score": 4, "verdict": "shortlist"}


def test_evaluate_unknown_job_is_an_error(tmp_path: Path) -> None:
    harness = Harness(tmp_path, [make_job()], [])
    msg = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "match_evaluate", "arguments": {"job_id": "missing"}},
    }

    reply = mcp.handle(harness.tools, msg, server_name="test", server_version="0.0.0")
    assert reply is not None
    result = reply["result"]
    assert result["isError"] is True
    assert "no job missing" in result["content"][0]["text"]
    assert harness.events == []


def test_shortlist_lists_matches(tmp_path: Path) -> None:
    harness = Harness(tmp_path, [make_job(), make_job(job_id="j2")], [REPLY, REPLY])
    harness.payload("match_evaluate", {"job_id": "j1"})
    harness.payload("match_evaluate", {"job_id": "j2"})

    payload = harness.payload("match_shortlist", {"min_score": 4, "limit": 10})

    assert payload["total"] == 2
    assert [item["job_id"] for item in payload["items"]] == ["j1", "j2"]
    assert all(isinstance(item["score"], int) for item in payload["items"])


def test_shortlist_rejects_limit_above_100(tmp_path: Path) -> None:
    harness = Harness(tmp_path, [], [])
    result = harness.call("match_shortlist", {"limit": 101})
    assert result["isError"] is True


def test_set_verdict_updates_match_and_emits_event(tmp_path: Path) -> None:
    harness = Harness(tmp_path, [make_job()], [REPLY])
    harness.payload("match_evaluate", {"job_id": "j1"})
    harness.events.clear()

    payload = harness.payload(
        "match_set_verdict",
        {"job_id": "j1", "verdict": "reject", "note": "not my stack"},
    )

    assert payload["verdict"] == "reject"
    assert payload["stage"] == "manual"
    assert payload["decided_by"] == "agent"
    assert payload["reasons"]["note"] == "not my stack"
    assert len(harness.events) == 1
    assert harness.events[0].kind == "match.evaluated"
    assert harness.events[0].data == {"job_id": "j1", "score": 4, "verdict": "reject"}


def test_tailor_returns_document_without_source(tmp_path: Path) -> None:
    harness = Harness(tmp_path, [make_job()], [VALID_RESUME])

    payload = harness.payload("match_tailor", {"job_id": "j1", "kind": "resume"})

    assert payload["job_id"] == "j1"
    assert payload["kind"] == "resume"
    assert payload["version"] == 1
    assert "source_md" not in payload
    assert payload["preview"] == VALID_RESUME.strip()[:600]
    assert len(harness.events) == 1
    assert harness.events[0].kind == "match.document_created"
    assert harness.events[0].actor == "agent"


def test_documents_lists_saved_documents(tmp_path: Path) -> None:
    harness = Harness(tmp_path, [make_job()], [VALID_RESUME])
    harness.payload("match_tailor", {"job_id": "j1", "kind": "resume"})

    payload = harness.payload("match_documents", {"job_id": "j1", "kind": "resume"})

    assert payload["total"] == 1
    item = payload["items"][0]
    assert item["job_id"] == "j1"
    assert item["kind"] == "resume"
    assert "source_md" not in item


def test_documents_unknown_job_is_an_error(tmp_path: Path) -> None:
    harness = Harness(tmp_path, [make_job()], [])
    result = harness.call("match_documents", {"job_id": "missing"})
    assert result["isError"] is True


@pytest.mark.parametrize("name", ["match_set_verdict", "match_tailor"])
def test_unknown_job_is_an_error_for_every_job_tool(tmp_path: Path, name: str) -> None:
    harness = Harness(tmp_path, [make_job()], [VALID_RESUME])
    arguments = {"job_id": "missing"}
    if name == "match_set_verdict":
        arguments["verdict"] = "shortlist"
    else:
        arguments["kind"] = "resume"

    result = harness.call(name, arguments)

    assert result["isError"] is True
    assert "no job missing" in result["content"][0]["text"]
    assert harness.events == []
    assert harness.llm.calls == []
