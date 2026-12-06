import json
import sqlite3

import pytest
from jso_core.db import connect
from jso_core.errors import NotFound
from jso_hunt.followups import digest, digest_markdown, due, mark_ghosted, snooze
from jso_hunt.store import get_application, list_events, migrate

STAMP = "2026-01-01T00:00:00Z"


@pytest.fixture
def conn():
    connection = connect(":memory:")
    migrate(connection)
    yield connection
    connection.close()


def _app(
    connection: sqlite3.Connection,
    job_id: str,
    *,
    status: str = "applied",
    next_action: str | None = None,
    next_action_at: str | None = None,
    title: str = "Backend Engineer",
    company: str | None = "Acme",
) -> int:
    cur = connection.execute(
        """
        INSERT INTO applications (job_id, title, company, status, channel, document_ids_json,
                                  next_action, next_action_at, created_at, updated_at)
        VALUES (?, ?, ?, ?, 'site', ?, ?, ?, ?, ?)
        """,
        (job_id, title, company, status, json.dumps([]), next_action, next_action_at, STAMP, STAMP),
    )
    return int(cur.lastrowid)


def _event(connection: sqlite3.Connection, app_id: int, at: str, type: str = "note") -> None:
    connection.execute(
        "INSERT INTO events (application_id, type, actor, data_json, at) VALUES (?, ?, 'you', '{}', ?)",
        (app_id, type, at),
    )


def test_due_boundaries(conn: sqlite3.Connection) -> None:
    old = _app(conn, "job-1", next_action_at="2026-12-01")
    same_day = _app(conn, "job-2", next_action_at="2026-12-05")
    end_of_day = _app(conn, "job-3", next_action_at="2026-12-05T23:59:59Z")
    after = _app(conn, "job-4", next_action_at="2026-12-06")
    _app(conn, "job-5")
    _app(conn, "job-6", status="rejected", next_action_at="2026-12-01")

    found = due(conn, on="2026-12-05")

    assert [app.id for app in found] == [old, same_day, end_of_day]
    assert after not in [app.id for app in found]


def test_due_defaults_to_today(conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jso_hunt.followups.today", lambda: "2026-12-05")
    wanted = _app(conn, "job-1", next_action_at="2026-12-05")

    assert [app.id for app in due(conn)] == [wanted]


def test_ghosting_only_touches_old_waiting_applications(conn: sqlite3.Connection) -> None:
    stale = _app(conn, "job-1", status="applied")
    _event(conn, stale, "2026-11-01T00:00:00Z", "created")
    _event(conn, stale, "2026-11-10T00:00:00Z")

    stale_screening = _app(conn, "job-2", status="screening")
    _event(conn, stale_screening, "2026-11-02T00:00:00Z", "created")

    boundary = _app(conn, "job-3", status="applied")
    _event(conn, boundary, "2026-11-14T00:00:00Z", "created")

    recent = _app(conn, "job-4", status="applied")
    _event(conn, recent, "2026-11-20T00:00:00Z", "created")

    revived = _app(conn, "job-5", status="applied")
    _event(conn, revived, "2026-11-01T00:00:00Z", "created")
    _event(conn, revived, "2026-12-01T00:00:00Z")

    interviewing = _app(conn, "job-6", status="interview")
    _event(conn, interviewing, "2026-11-01T00:00:00Z", "created")

    rejected = _app(conn, "job-7", status="rejected")
    _event(conn, rejected, "2026-11-01T00:00:00Z", "created")

    events = mark_ghosted(conn, days=21, now="2026-12-05T00:00:00Z")

    ghosted = {event.subject for event in events}
    assert ghosted == {f"application:{stale}", f"application:{stale_screening}"}
    assert all(event.kind == "hunt.status_changed" for event in events)

    assert get_application(conn, stale).status == "ghosted"
    assert get_application(conn, stale_screening).status == "ghosted"
    for app_id in (boundary, recent, revived, interviewing, rejected):
        assert get_application(conn, app_id).status != "ghosted"

    note = list_events(conn, stale)[-1]
    assert note.data["note"] == "No reply in 21 days"


def test_snooze_sets_action_and_keeps_existing_one(conn: sqlite3.Connection) -> None:
    blank = _app(conn, "job-1")

    snoozed = snooze(conn, blank, "2026-12-10", actor="you")

    assert snoozed.next_action == "Follow up"
    assert snoozed.next_action_at == "2026-12-10"

    planned = _app(conn, "job-2", next_action="Send follow-up")

    kept = snooze(conn, planned, "2026-12-12", actor="you")

    assert kept.next_action == "Send follow-up"
    assert kept.next_action_at == "2026-12-12"


def test_snooze_missing_application_raises(conn: sqlite3.Connection) -> None:
    with pytest.raises(NotFound):
        snooze(conn, 999, "2026-12-10", actor="you")


def test_digest_shape_and_windows(conn: sqlite3.Connection) -> None:
    due_id = _app(conn, "job-1", next_action="Send CV", next_action_at="2026-12-01", title="Due Job")
    upcoming_id = _app(conn, "job-2", next_action="Call back", next_action_at="2026-12-06", title="Next Job")
    _app(conn, "job-3", next_action_at="2026-12-20", title="Far Job")
    _app(conn, "job-4", status="accepted", next_action_at="2026-12-01", title="Accepted Job")

    result = digest(conn, on="2026-12-05", upcoming_days=3)

    assert result["date"] == "2026-12-05"
    assert [item["id"] for item in result["due"]] == [due_id]
    assert [item["id"] for item in result["upcoming"]] == [upcoming_id]
    assert set(result["due"][0]) == {
        "id",
        "title",
        "company",
        "status",
        "next_action",
        "next_action_at",
    }
    assert set(result["upcoming"][0]) == {
        "id",
        "title",
        "company",
        "next_action",
        "next_action_at",
    }
    assert result["counts"]["draft"] == 0
    assert result["counts"]["applied"] == 3


def test_digest_markdown_truncates_lists(conn: sqlite3.Connection) -> None:
    for index in range(18):
        _app(conn, f"job-{index}", next_action_at="2026-12-01", title=f"Job {index}")

    result = digest(conn, on="2026-12-05")
    markdown = digest_markdown(result)

    assert len(markdown) < 4000
    assert markdown.count("\n- ") == 15
    assert "+3 more" in markdown


def test_digest_markdown_handles_empty_digest(conn: sqlite3.Connection) -> None:
    markdown = digest_markdown(digest(conn, on="2026-12-05"))

    assert "Due: none" in markdown
    assert "Upcoming: none" in markdown
