import json
import sqlite3

import pytest
from jso_core.db import connect
from jso_core.llm import FakeLLM
from jso_core.mcp import handle
from jso_core.profile import Contact as ProfileContact
from jso_core.profile import Filters, Profile
from jso_core.records import Event, JobRecord, Salary
from jso_hunt.offers import MarketStats, save_offer
from jso_hunt.store import migrate
from jso_hunt.tools import HuntContext, tools

PROFILE = Profile(
    about_md="## Stories\n\n### Migration story\nMoved billing without downtime.\n",
    resume_md="Backend engineer with ten years of experience.",
    filters=Filters(),
    contact=ProfileContact(name="Ada"),
    hash="hash",
)


@pytest.fixture
def conn():
    connection = connect(":memory:")
    migrate(connection)
    yield connection
    connection.close()


def _job(job_id: str = "job-1", company: str = "Acme") -> JobRecord:
    return JobRecord(
        job_id=job_id,
        title="Backend Engineer",
        company=company,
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


def _harness(
    conn: sqlite3.Connection,
    *,
    llm: FakeLLM | None = None,
    jobs: dict[str, JobRecord] | None = None,
    market: dict[int, MarketStats] | None = None,
) -> tuple[HuntContext, list[Event], FakeLLM]:
    fake = llm or FakeLLM([])
    known = jobs or {"job-1": _job()}
    events: list[Event] = []
    ctx = HuntContext(
        conn=lambda: conn,
        get_job=known.get,
        get_profile=lambda: PROFILE,
        get_llm=lambda: fake,
        market_for=lambda app_id: (market or {}).get(app_id),
        on_events=events.extend,
    )
    return ctx, events, fake


def _call(ctx: HuntContext, name: str, **arguments: object) -> dict:
    tool_map = {tool.name: tool for tool in tools(ctx)}
    reply = handle(
        tool_map,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
        server_name="hunt",
        server_version="0.1.0",
    )
    assert reply is not None
    return reply["result"]


def _data(result: dict) -> dict:
    assert result.get("isError") is not True, result
    return json.loads(result["content"][0]["text"])


def _pack() -> dict:
    return {
        "company_brief": "Acme builds payments tools.",
        "role_summary": "- Go services\n- On-call",
        "pitch": "I am a backend engineer.",
        "likely_questions": [
            {"q": f"Question {index}?", "why": "posting line", "answer_hint": "use a resume fact"} for index in range(9)
        ],
        "story_map": [{"requirement": "Go services", "story": "Migration story"}],
        "questions_to_ask": ["How is on-call handled?"],
        "red_flags": ["On-call rotation is not described."],
    }


def test_tools_list_has_all_names_and_required_props(conn: sqlite3.Connection) -> None:
    ctx, _, _ = _harness(conn)
    tool_map = {tool.name: tool for tool in tools(ctx)}

    assert set(tool_map) == {
        "hunt_apply",
        "hunt_update",
        "hunt_pipeline",
        "hunt_application",
        "hunt_due",
        "hunt_prep",
        "hunt_offers",
        "hunt_contacts",
    }
    assert tool_map["hunt_apply"].required == ("job_id",)
    assert tool_map["hunt_update"].required == ("application_id",)
    assert tool_map["hunt_application"].required == ("application_id",)
    assert tool_map["hunt_prep"].required == ("application_id",)
    assert tool_map["hunt_apply"].schema()["required"] == ["job_id"]
    assert tool_map["hunt_contacts"].props["add"]["required"] == ["name"]


def test_apply_creates_application_and_emits_event(conn: sqlite3.Connection) -> None:
    ctx, events, _ = _harness(conn)

    app = _data(
        _call(
            ctx,
            "hunt_apply",
            job_id="job-1",
            status="applied",
            document_ids=[3, 4],
            notes="Referred by Ada",
        )
    )

    assert app["job_id"] == "job-1"
    assert app["status"] == "applied"
    assert app["company"] == "Acme"
    assert app["document_ids"] == [3, 4]
    assert [event.kind for event in events] == ["hunt.application_created"]
    assert events[0].data["application_id"] == app["id"]


def test_apply_conflict_message_contains_application_id(conn: sqlite3.Connection) -> None:
    ctx, events, _ = _harness(conn)
    app = _data(_call(ctx, "hunt_apply", job_id="job-1"))

    result = _call(ctx, "hunt_apply", job_id="job-1")

    assert result["isError"] is True
    error = json.loads(result["content"][0]["text"])["error"]
    assert str(app["id"]) in error
    assert len(events) == 1


def test_apply_unknown_job_is_error(conn: sqlite3.Connection) -> None:
    ctx, _, _ = _harness(conn)

    result = _call(ctx, "hunt_apply", job_id="missing")

    assert result["isError"] is True


def test_update_status_next_action_and_log(conn: sqlite3.Connection) -> None:
    ctx, events, _ = _harness(conn)
    app = _data(_call(ctx, "hunt_apply", job_id="job-1"))

    updated = _data(
        _call(
            ctx,
            "hunt_update",
            application_id=app["id"],
            status="screening",
            note="Recruiter replied",
            next_action="Send availability",
            next_action_at="2026-02-01",
            log_type="email",
            log_text="Sent intro",
        )
    )

    assert updated["application"]["status"] == "screening"
    assert updated["application"]["next_action"] == "Send availability"
    assert updated["application"]["next_action_at"] == "2026-02-01"
    assert [entry["type"] for entry in updated["timeline"]] == ["created", "status_change", "email"]
    assert updated["timeline"][-1]["data"]["text"] == "Sent intro"
    assert [event.kind for event in events] == [
        "hunt.application_created",
        "hunt.status_changed",
    ]


def test_update_attaches_documents_to_a_draft(conn: sqlite3.Connection) -> None:
    ctx, _, _ = _harness(conn)
    app = _data(_call(ctx, "hunt_apply", job_id="job-1"))

    updated = _data(_call(ctx, "hunt_update", application_id=app["id"], document_ids=[4, 7]))

    assert updated["application"]["document_ids"] == [4, 7]
    assert updated["application"]["status"] == "draft"
    assert updated["timeline"][-1]["type"] == "documents_changed"


def test_pipeline_filters_and_counts(conn: sqlite3.Connection) -> None:
    ctx, _, _ = _harness(
        conn,
        jobs={"job-1": _job(), "job-2": _job("job-2", company="Beta")},
    )
    first = _data(_call(ctx, "hunt_apply", job_id="job-1", status="applied"))
    second = _data(_call(ctx, "hunt_apply", job_id="job-2"))

    data = _data(_call(ctx, "hunt_pipeline"))
    assert set(data) == {"counts", "items"}
    assert {item["id"] for item in data["items"]} == {first["id"], second["id"]}
    assert data["counts"]["applied"] == 1
    assert data["counts"]["draft"] == 1

    filtered = _data(_call(ctx, "hunt_pipeline", status="draft", company="Beta"))
    assert [item["id"] for item in filtered["items"]] == [second["id"]]

    everything = _data(_call(ctx, "hunt_pipeline", status="all"))
    assert len(everything["items"]) == 2


def test_application_returns_detail(conn: sqlite3.Connection) -> None:
    ctx, _, _ = _harness(conn)
    app = _data(_call(ctx, "hunt_apply", job_id="job-1"))

    data = _data(_call(ctx, "hunt_application", application_id=app["id"]))

    assert data["application"]["id"] == app["id"]
    assert [entry["type"] for entry in data["timeline"]] == ["created"]
    assert data["prep"] == {}
    assert data["offer"] is None
    assert data["contacts"] == []


def test_prep_defaults_to_status_stage_and_appears_in_application(
    conn: sqlite3.Connection,
) -> None:
    ctx, events, _ = _harness(conn, llm=FakeLLM([_pack(), _pack()]))
    app = _data(_call(ctx, "hunt_apply", job_id="job-1", status="applied"))
    _data(_call(ctx, "hunt_update", application_id=app["id"], status="screening"))

    first = _data(_call(ctx, "hunt_prep", application_id=app["id"]))
    assert first["stage"] == "screening"
    assert "## Company" in first["pack_md"]
    assert events[-1].kind == "hunt.prep_created"

    second = _data(_call(ctx, "hunt_prep", application_id=app["id"], stage="final"))
    assert second["stage"] == "final"

    detail = _data(_call(ctx, "hunt_application", application_id=app["id"]))
    assert detail["prep"]["screening"] == first["pack_md"]
    assert detail["prep"]["final"] == second["pack_md"]


def test_prep_without_prep_status_defaults_to_interview(conn: sqlite3.Connection) -> None:
    ctx, _, _ = _harness(conn, llm=FakeLLM([_pack()]))
    app = _data(_call(ctx, "hunt_apply", job_id="job-1"))

    data = _data(_call(ctx, "hunt_prep", application_id=app["id"]))

    assert data["stage"] == "interview"


def test_offers_comparison_with_market_and_counter(conn: sqlite3.Connection) -> None:
    llm = FakeLLM(["I am excited, and would like a base of 110000."])
    ctx, _, _ = _harness(conn, llm=llm)
    app = _data(_call(ctx, "hunt_apply", job_id="job-1"))
    save_offer(conn, app["id"], actor="you", base=90000, bonus=10000, currency="EUR")
    ctx = HuntContext(
        conn=ctx.conn,
        get_job=ctx.get_job,
        get_profile=ctx.get_profile,
        get_llm=ctx.get_llm,
        market_for=lambda _app_id: MarketStats(n=10, p25=80000, p50=90000, p75=100000, currency="EUR"),
        on_events=ctx.on_events,
    )

    data = _data(
        _call(
            ctx,
            "hunt_offers",
            application_ids=[app["id"]],
            counter_for=app["id"],
            target=110000,
        )
    )

    assert [item["application_id"] for item in data["comparison"]] == [app["id"]]
    assert data["comparison"][0]["total_cash"] == 100000
    assert data["comparison"][0]["market"]["p50"] == 90000
    assert data["counter"].startswith("I am excited")
    assert len(llm.calls) == 1


def test_offers_without_counter_for_returns_null(conn: sqlite3.Connection) -> None:
    ctx, _, _ = _harness(conn)
    app = _data(_call(ctx, "hunt_apply", job_id="job-1"))
    save_offer(conn, app["id"], actor="you", base=90000, currency="EUR")

    data = _data(_call(ctx, "hunt_offers"))

    assert len(data["comparison"]) == 1
    assert data["counter"] is None


def test_contacts_add_link_and_list(conn: sqlite3.Connection) -> None:
    ctx, _, _ = _harness(conn)
    app = _data(_call(ctx, "hunt_apply", job_id="job-1"))

    added = _data(
        _call(
            ctx,
            "hunt_contacts",
            add={"name": "Grace", "company": "Acme", "relation": "referrer"},
            link_to_application=app["id"],
        )
    )
    assert [item["name"] for item in added["items"]] == ["Grace"]

    detail = _data(_call(ctx, "hunt_application", application_id=app["id"]))
    assert [item["name"] for item in detail["contacts"]] == ["Grace"]

    assert _data(_call(ctx, "hunt_contacts", q="nobody"))["items"] == []
    assert len(_data(_call(ctx, "hunt_contacts"))["items"]) == 1


def test_contacts_add_requires_name(conn: sqlite3.Connection) -> None:
    ctx, _, _ = _harness(conn)

    result = _call(ctx, "hunt_contacts", add={"company": "Acme"})

    assert result["isError"] is True


def test_due_returns_digest(conn: sqlite3.Connection) -> None:
    ctx, _, _ = _harness(conn)
    app = _data(_call(ctx, "hunt_apply", job_id="job-1", status="applied"))
    _data(
        _call(
            ctx,
            "hunt_update",
            application_id=app["id"],
            next_action="Follow up",
            next_action_at="2026-02-01",
        )
    )

    data = _data(_call(ctx, "hunt_due", on="2026-02-01"))

    assert data["date"] == "2026-02-01"
    assert [item["id"] for item in data["due"]] == [app["id"]]
    assert set(data) == {"date", "due", "upcoming", "counts"}


def test_update_without_log_text_changes_nothing(conn: sqlite3.Connection) -> None:
    ctx, _, _ = _harness(conn)
    app = _data(_call(ctx, "hunt_apply", job_id="job-1"))

    result = _call(ctx, "hunt_update", application_id=app["id"], status="applied", log_type="note")

    assert result["isError"] is True
    detail = _data(_call(ctx, "hunt_application", application_id=app["id"]))
    assert detail["application"]["status"] == "draft"


def test_contacts_add_with_unknown_application_adds_nothing(conn: sqlite3.Connection) -> None:
    ctx, _, _ = _harness(conn)

    result = _call(ctx, "hunt_contacts", add={"name": "Grace"}, link_to_application=999)

    assert result["isError"] is True
    assert _data(_call(ctx, "hunt_contacts"))["items"] == []
