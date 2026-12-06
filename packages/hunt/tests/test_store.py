import json
import sqlite3

import pytest
from jso_core.db import connect
from jso_core.errors import InvalidInput, NotFound
from jso_hunt.schema import MIGRATIONS
from jso_hunt.store import (
    ACTIVE,
    STATUSES,
    TERMINAL,
    WAITING_ON_THEM,
    Application,
    add_event,
    counts_by_status,
    get_application,
    get_application_by_job,
    list_applications,
    list_events,
    migrate,
)

STAMP = "2026-01-01T00:00:00Z"


@pytest.fixture
def conn():
    connection = connect(":memory:")
    migrate(connection)
    yield connection
    connection.close()


def _insert(
    connection: sqlite3.Connection,
    job_id: str,
    *,
    title: str = "Backend Engineer",
    company: str | None = "Acme",
    status: str = "applied",
    document_ids: tuple[int, ...] = (),
    next_action_at: str | None = None,
    created_at: str = STAMP,
    updated_at: str = STAMP,
    channel: str = "site",
) -> int:
    cur = connection.execute(
        """
        INSERT INTO applications (job_id, title, company, status, channel, document_ids_json,
                                  next_action_at, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job_id,
            title,
            company,
            status,
            channel,
            json.dumps(list(document_ids)),
            next_action_at,
            created_at,
            updated_at,
        ),
    )
    return int(cur.lastrowid)


def test_migrate_twice(conn: sqlite3.Connection) -> None:
    migrate(conn)

    tables = {found["name"] for found in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
    assert {"applications", "events", "contacts", "application_contacts", "prep", "offers"} <= tables
    version = conn.execute("SELECT version FROM schema_versions WHERE package = 'hunt'").fetchone()
    assert version["version"] == len(MIGRATIONS)


def test_job_id_is_unique(conn: sqlite3.Connection) -> None:
    _insert(conn, "job-1")
    with pytest.raises(sqlite3.IntegrityError):
        _insert(conn, "job-1")


def test_events_are_deleted_with_application(conn: sqlite3.Connection) -> None:
    app_id = _insert(conn, "job-1")
    add_event(conn, app_id, "created", "you")
    add_event(conn, app_id, "note", "agent", {"text": "called"})
    assert len(list_events(conn, app_id)) == 2

    conn.execute("DELETE FROM applications WHERE id = ?", (app_id,))

    assert list_events(conn, app_id) == []


def test_get_application_reads_documents(conn: sqlite3.Connection) -> None:
    app_id = _insert(conn, "job-1", document_ids=(3, 5))

    found = get_application(conn, app_id)

    assert found is not None
    assert isinstance(found, Application)
    assert found.document_ids == (3, 5)
    assert found.company == "Acme"
    assert get_application(conn, app_id + 1) is None


def test_get_application_by_job(conn: sqlite3.Connection) -> None:
    app_id = _insert(conn, "job-1")

    assert get_application_by_job(conn, "job-1").id == app_id  # type: ignore[union-attr]
    assert get_application_by_job(conn, "job-2") is None


def test_application_to_dict(conn: sqlite3.Connection) -> None:
    found = get_application(conn, _insert(conn, "job-1"))
    assert found is not None

    dumped = found.to_dict()

    assert dumped["job_id"] == "job-1"
    assert dumped["document_ids"] == ()
    assert set(dumped) >= {"id", "status", "channel", "created_at", "updated_at"}


def test_list_applications_without_filters(conn: sqlite3.Connection) -> None:
    _insert(conn, "job-1", updated_at="2026-01-02T00:00:00Z")
    _insert(conn, "job-2", updated_at="2026-01-03T00:00:00Z")

    total, found = list_applications(conn)

    assert total == 2
    assert [item.job_id for item in found] == ["job-2", "job-1"]


def test_list_applications_by_statuses(conn: sqlite3.Connection) -> None:
    _insert(conn, "job-1", status="applied")
    _insert(conn, "job-2", status="offer")
    _insert(conn, "job-3", status="rejected")

    total, found = list_applications(conn, statuses=["applied", "offer"])

    assert total == 2
    assert {item.job_id for item in found} == {"job-1", "job-2"}


def test_list_applications_by_job_ids(conn: sqlite3.Connection) -> None:
    _insert(conn, "job-1")
    _insert(conn, "job-2")
    _insert(conn, "job-3")

    total, found = list_applications(conn, job_ids=["job-1", "job-3"])

    assert total == 2
    assert {item.job_id for item in found} == {"job-1", "job-3"}


def test_list_applications_due_before(conn: sqlite3.Connection) -> None:
    _insert(conn, "job-1", next_action_at="2026-01-10")
    _insert(conn, "job-2", next_action_at="2026-02-10")
    _insert(conn, "job-3", next_action_at=None)

    total, found = list_applications(conn, due_before="2026-01-31")

    assert total == 1
    assert [item.job_id for item in found] == ["job-1"]


def test_list_applications_by_company_ignores_case(conn: sqlite3.Connection) -> None:
    _insert(conn, "job-1", company="Acme")
    _insert(conn, "job-2", company="Globex")
    _insert(conn, "job-3", company=None)

    total, found = list_applications(conn, company="ACME")

    assert total == 1
    assert [item.job_id for item in found] == ["job-1"]


def test_list_applications_sort_created(conn: sqlite3.Connection) -> None:
    _insert(conn, "job-1", created_at="2026-01-05T00:00:00Z")
    _insert(conn, "job-2", created_at="2026-01-01T00:00:00Z")

    _, found = list_applications(conn, sort="created")

    assert [item.job_id for item in found] == ["job-1", "job-2"]


def test_list_applications_sort_next_action_puts_empty_last(conn: sqlite3.Connection) -> None:
    _insert(conn, "job-1", next_action_at=None)
    _insert(conn, "job-2", next_action_at="2026-02-01")
    _insert(conn, "job-3", next_action_at="2026-01-01")

    _, found = list_applications(conn, sort="next_action")

    assert [item.job_id for item in found] == ["job-3", "job-2", "job-1"]


def test_list_applications_pages(conn: sqlite3.Connection) -> None:
    for index in range(5):
        _insert(conn, f"job-{index}", updated_at=f"2026-01-0{index + 1}T00:00:00Z")

    total, found = list_applications(conn, limit=2, offset=1)

    assert total == 5
    assert len(found) == 2


def test_list_applications_empty_filter_matches_nothing(conn: sqlite3.Connection) -> None:
    _insert(conn, "job-1")

    assert list_applications(conn, statuses=[]) == (0, [])
    assert list_applications(conn, job_ids=[]) == (0, [])


def test_list_applications_rejects_unknown_sort(conn: sqlite3.Connection) -> None:
    with pytest.raises(InvalidInput):
        list_applications(conn, sort="random")  # type: ignore[arg-type]


def test_add_event_returns_entry(conn: sqlite3.Connection) -> None:
    app_id = _insert(conn, "job-1")

    entry = add_event(conn, app_id, "status_change", "agent", {"from": "applied", "to": "screening"}, at=STAMP)

    assert entry.id > 0
    assert entry.application_id == app_id
    assert entry.type == "status_change"
    assert entry.actor == "agent"
    assert entry.data == {"from": "applied", "to": "screening"}
    assert entry.at == STAMP
    assert entry.to_dict()["data"] == {"from": "applied", "to": "screening"}


def test_add_event_defaults_to_empty_data(conn: sqlite3.Connection) -> None:
    entry = add_event(conn, _insert(conn, "job-1"), "created", "you")
    assert entry.data == {}


def test_add_event_updates_application_timestamp(conn: sqlite3.Connection) -> None:
    app_id = _insert(conn, "job-1")

    add_event(conn, app_id, "note", "you", {"text": "hi"})

    found = get_application(conn, app_id)
    assert found is not None
    assert found.updated_at > STAMP


def test_add_event_unknown_application(conn: sqlite3.Connection) -> None:
    with pytest.raises(NotFound):
        add_event(conn, 123, "note", "you")


def test_add_event_validates_type_and_actor(conn: sqlite3.Connection) -> None:
    app_id = _insert(conn, "job-1")

    with pytest.raises(InvalidInput):
        add_event(conn, app_id, "party", "you")
    with pytest.raises(InvalidInput):
        add_event(conn, app_id, "note", "robot")


def test_list_events_oldest_first(conn: sqlite3.Connection) -> None:
    app_id = _insert(conn, "job-1")
    add_event(conn, app_id, "note", "you", at="2026-01-03T00:00:00Z")
    add_event(conn, app_id, "created", "system", at="2026-01-01T00:00:00Z")
    add_event(conn, app_id, "call", "you", at="2026-01-02T00:00:00Z")

    assert [entry.type for entry in list_events(conn, app_id)] == ["created", "call", "note"]


def test_counts_by_status_has_every_status(conn: sqlite3.Connection) -> None:
    assert set(counts_by_status(conn)) == STATUSES
    assert len(counts_by_status(conn)) == 10


def test_counts_by_status_counts_rows(conn: sqlite3.Connection) -> None:
    _insert(conn, "job-1", status="applied")
    _insert(conn, "job-2", status="applied")
    _insert(conn, "job-3", status="rejected")

    counts = counts_by_status(conn)

    assert counts["applied"] == 2
    assert counts["rejected"] == 1
    assert counts["offer"] == 0


def test_status_groups_partition_all_statuses() -> None:
    assert ACTIVE | TERMINAL == STATUSES
    assert not ACTIVE & TERMINAL
    assert WAITING_ON_THEM <= ACTIVE
