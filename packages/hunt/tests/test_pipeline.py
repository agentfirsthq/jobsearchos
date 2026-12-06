import sqlite3

import pytest
from jso_core.clock import add_days, now, today
from jso_core.db import connect
from jso_core.errors import Conflict, InvalidInput, NotFound
from jso_core.records import JobRecord, Salary
from jso_hunt.pipeline import (
    create_application,
    delete_application,
    log,
    record_posting_closed,
    set_status,
    update_application,
)
from jso_hunt.store import get_application, list_events, migrate

PAST = "2020-01-01T00:00:00Z"


@pytest.fixture
def conn():
    connection = connect(":memory:")
    migrate(connection)
    yield connection
    connection.close()


def _job(job_id: str = "job-1", *, open: bool = True) -> JobRecord:
    return JobRecord(
        job_id=job_id,
        title="Backend Engineer",
        company="Acme",
        url="https://example.com/job-1",
        description="Build things",
        location="Berlin",
        remote_type="hybrid",
        country="DE",
        salary=Salary(min=60000, max=80000, currency="EUR"),
        posted_at="2026-01-01",
        source="ats",
        open=open,
    )


def _offer(conn: sqlite3.Connection, app_id: int, deadline: str | None) -> None:
    stamp = now()
    conn.execute(
        """
        INSERT INTO offers (application_id, deadline, created_at, updated_at)
        VALUES (?, ?, ?, ?)
        """,
        (app_id, deadline, stamp, stamp),
    )


def _types(conn: sqlite3.Connection, app_id: int) -> list[str]:
    return [entry.type for entry in list_events(conn, app_id)]


def test_create_defaults_to_draft(conn: sqlite3.Connection) -> None:
    app, events = create_application(conn, _job(), actor="you")

    assert app.status == "draft"
    assert app.channel == "site"
    assert app.applied_at is None
    assert app.next_action is None
    assert app.next_action_at is None
    assert app.posting_closed_at is None
    assert _types(conn, app.id) == ["created"]
    entry = list_events(conn, app.id)[0]
    assert entry.data == {"status": "draft"}
    assert entry.actor == "you"
    assert len(events) == 1
    assert events[0].kind == "hunt.application_created"
    assert events[0].subject == f"application:{app.id}"
    assert events[0].data == {"application_id": app.id, "job_id": "job-1"}


def test_create_applies_the_initial_status(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you", status="applied")

    assert app.status == "applied"
    assert app.applied_at is not None
    assert app.next_action == "Follow up"
    assert app.next_action_at == add_days(today(), 7)


def test_create_stores_channel_documents_and_notes(conn: sqlite3.Connection) -> None:
    app, _ = create_application(
        conn,
        _job(),
        actor="agent",
        channel="referral",
        document_ids=(2, 4),
        notes="via a friend",
    )

    assert app.channel == "referral"
    assert app.document_ids == (2, 4)
    assert app.notes == "via a friend"


def test_create_conflicts_on_an_existing_application(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you")

    with pytest.raises(Conflict) as raised:
        create_application(conn, _job(), actor="you")

    assert str(app.id) in str(raised.value)


def test_create_with_a_closed_job_marks_the_posting(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(open=False), actor="you")

    assert app.posting_closed_at is not None
    assert app.status == "draft"
    assert _types(conn, app.id) == ["created", "posting_closed"]


def test_create_rejects_an_unknown_status(conn: sqlite3.Connection) -> None:
    with pytest.raises(InvalidInput):
        create_application(conn, _job(), actor="you", status="hired")  # type: ignore[arg-type]


def test_applied_sets_applied_at_once(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you", status="applied")
    app, _ = set_status(conn, app.id, "screening", actor="you")
    app, _ = set_status(conn, app.id, "applied", actor="you")

    stored = get_application(conn, app.id)
    assert stored is not None
    assert stored.applied_at == app.applied_at

    conn.execute("UPDATE applications SET applied_at = ? WHERE id = ?", (PAST, app.id))
    staged, _ = set_status(conn, app.id, "screening", actor="you")
    assert staged.status == "screening"
    staged, _ = set_status(conn, app.id, "applied", actor="you")
    assert staged.applied_at == PAST


def test_applied_keeps_a_planned_next_action(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you")
    update_application(conn, app.id, actor="you", next_action="Ping", next_action_at="2026-02-01")

    app, _ = set_status(conn, app.id, "applied", actor="you")

    assert app.next_action == "Ping"
    assert app.next_action_at == "2026-02-01"


@pytest.mark.parametrize("status", ["screening", "interview", "final"])
def test_stage_statuses_clear_next_action(conn: sqlite3.Connection, status: str) -> None:
    app, _ = create_application(conn, _job(), actor="you", status="applied")
    assert app.next_action is not None

    app, _ = set_status(conn, app.id, status, actor="you")  # type: ignore[arg-type]

    assert app.status == status
    assert app.next_action is None
    assert app.next_action_at is None


@pytest.mark.parametrize("status", ["screening", "interview", "final"])
def test_stage_statuses_take_the_caller_next_action(conn: sqlite3.Connection, status: str) -> None:
    app, _ = create_application(conn, _job(), actor="you")

    app, _ = set_status(
        conn,
        app.id,
        status,  # type: ignore[arg-type]
        actor="you",
        next_action="Prepare",
        next_action_at="2026-03-01",
    )

    assert app.next_action == "Prepare"
    assert app.next_action_at == "2026-03-01"


def test_offer_uses_the_offer_deadline(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you")
    _offer(conn, app.id, "2026-04-15")

    app, _ = set_status(conn, app.id, "offer", actor="you")

    assert app.next_action == "Decide on offer"
    assert app.next_action_at == "2026-04-15"


def test_offer_without_a_row_has_no_date(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you", status="applied")

    app, _ = set_status(conn, app.id, "offer", actor="you")

    assert app.next_action == "Decide on offer"
    assert app.next_action_at is None


@pytest.mark.parametrize("status", ["accepted", "rejected", "withdrawn", "ghosted"])
def test_terminal_statuses_clear_next_action(conn: sqlite3.Connection, status: str) -> None:
    app, _ = create_application(conn, _job(), actor="you", status="applied")

    app, _ = set_status(conn, app.id, status, actor="you")  # type: ignore[arg-type]

    assert app.status == status
    assert app.next_action is None
    assert app.next_action_at is None


def test_draft_target_changes_only_the_status(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you", status="applied")

    app, _ = set_status(conn, app.id, "draft", actor="you")

    assert app.status == "draft"
    assert app.applied_at is not None
    assert app.next_action == "Follow up"


def test_same_status_is_a_no_op(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you", status="applied")
    before = get_application(conn, app.id)
    events_before = list_events(conn, app.id)

    result, events = set_status(conn, app.id, "applied", actor="you", note="again")

    assert result == before
    assert events == []
    assert list_events(conn, app.id) == events_before


def test_status_change_writes_a_row_and_an_event(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you")

    app, events = set_status(conn, app.id, "applied", actor="you", note="sent it")

    entry = list_events(conn, app.id)[-1]
    assert entry.type == "status_change"
    assert entry.data == {"from": "draft", "to": "applied", "note": "sent it"}
    assert len(events) == 1
    assert events[0].kind == "hunt.status_changed"
    assert events[0].data == {"application_id": app.id, "from": "draft", "to": "applied"}


def test_set_status_unknown_application(conn: sqlite3.Connection) -> None:
    with pytest.raises(NotFound):
        set_status(conn, 123, "applied", actor="you")


def test_update_application_fields(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you")

    updated = update_application(
        conn,
        app.id,
        actor="you",
        channel="email",
        notes="followed up",
        next_action="Call",
        next_action_at="2026-05-01",
    )

    assert updated.channel == "email"
    assert updated.notes == "followed up"
    assert updated.next_action == "Call"
    assert updated.next_action_at == "2026-05-01"
    assert _types(conn, app.id) == ["created"]


def test_update_application_clears_next_action(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you", status="applied")

    updated = update_application(conn, app.id, actor="you", clear_next_action=True)

    assert updated.next_action is None
    assert updated.next_action_at is None


def test_update_documents_writes_a_row_only_on_change(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you", document_ids=(1,))

    same = update_application(conn, app.id, actor="you", document_ids=(1,))
    assert same.document_ids == (1,)
    assert _types(conn, app.id) == ["created"]

    changed = update_application(conn, app.id, actor="you", document_ids=(1, 2))
    assert changed.document_ids == (1, 2)
    assert _types(conn, app.id) == ["created", "documents_changed"]


def test_log_records_text_and_extra(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you")

    entry = log(conn, app.id, "note", "called them", actor="you", extra={"source": "phone"})

    assert entry.type == "note"
    assert entry.data == {"text": "called them", "source": "phone"}
    assert _types(conn, app.id) == ["created", "note"]


def test_log_interview_sets_a_future_next_action(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you")
    scheduled_at = add_days(now(), 2)

    log(
        conn,
        app.id,
        "interview",
        "first round",
        actor="agent",
        extra={"stage": "screening", "with": "Dana", "scheduled_at": scheduled_at},
    )

    stored = get_application(conn, app.id)
    assert stored is not None
    assert stored.next_action_at == scheduled_at


def test_log_interview_in_the_past_keeps_next_action(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you")

    log(conn, app.id, "interview", "was yesterday", actor="you", extra={"scheduled_at": PAST})

    stored = get_application(conn, app.id)
    assert stored is not None
    assert stored.next_action_at is None


def test_log_rejects_an_unknown_type(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you")

    with pytest.raises(InvalidInput):
        log(conn, app.id, "party", "text", actor="you")  # type: ignore[arg-type]


def test_record_posting_closed_is_idempotent(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you", status="applied")

    closed = record_posting_closed(conn, "job-1", at="2026-06-01T00:00:00Z")

    assert closed is not None
    assert closed.posting_closed_at == "2026-06-01T00:00:00Z"
    assert closed.status == "applied"
    assert sorted(_types(conn, app.id)) == ["created", "posting_closed"]

    assert record_posting_closed(conn, "job-1") is None
    assert sorted(_types(conn, app.id)) == ["created", "posting_closed"]


def test_record_posting_closed_without_an_application(conn: sqlite3.Connection) -> None:
    assert record_posting_closed(conn, "job-404") is None


def test_delete_application_removes_the_row_and_its_events(conn: sqlite3.Connection) -> None:
    app, _ = create_application(conn, _job(), actor="you")

    delete_application(conn, app.id)

    assert get_application(conn, app.id) is None
    assert list_events(conn, app.id) == []
    with pytest.raises(NotFound):
        delete_application(conn, app.id)


def test_create_rejects_an_unknown_channel(conn: sqlite3.Connection) -> None:
    with pytest.raises(InvalidInput):
        create_application(conn, _job(), actor="you", channel="fax")
