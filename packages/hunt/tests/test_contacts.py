import json
import sqlite3

import pytest
from jso_core.db import connect
from jso_core.errors import InvalidInput, NotFound
from jso_hunt.contacts import (
    add_contact,
    delete_contact,
    get_contact,
    link_contact,
    list_contacts,
    unlink_contact,
    update_contact,
)
from jso_hunt.store import list_events, migrate

STAMP = "2026-01-01T00:00:00Z"


@pytest.fixture
def conn():
    connection = connect(":memory:")
    migrate(connection)
    yield connection
    connection.close()


def _application(connection: sqlite3.Connection, job_id: str = "job-1") -> int:
    cur = connection.execute(
        """
        INSERT INTO applications (job_id, title, company, status, channel, document_ids_json,
                                  created_at, updated_at)
        VALUES (?, 'Backend Engineer', 'Acme', 'applied', 'site', ?, ?, ?)
        """,
        (job_id, json.dumps([]), STAMP, STAMP),
    )
    return int(cur.lastrowid)


def _link_rows(connection: sqlite3.Connection, app_id: int, contact_id: int) -> int:
    found = connection.execute(
        "SELECT COUNT(*) AS n FROM application_contacts WHERE application_id = ? AND contact_id = ?",
        (app_id, contact_id),
    ).fetchone()
    return int(found["n"])


def test_add_and_get_contact(conn: sqlite3.Connection) -> None:
    contact = add_contact(
        conn,
        name="Ada",
        company="Acme",
        role="Recruiter",
        email="ada@acme.com",
        link="https://example.com/ada",
        relation="recruiter",
        notes="Met at fair",
    )

    assert contact.id > 0
    assert contact.name == "Ada"
    assert contact.relation == "recruiter"
    assert contact.notes == "Met at fair"
    assert get_contact(conn, contact.id) == contact


def test_add_rejects_unknown_relation(conn: sqlite3.Connection) -> None:
    with pytest.raises(InvalidInput):
        add_contact(conn, name="Ada", relation="boss")


def test_update_contact_fields(conn: sqlite3.Connection) -> None:
    contact = add_contact(conn, name="Ada", company="Acme")

    updated = update_contact(conn, contact.id, company="NewCo", notes="called", relation="referrer")

    assert updated.company == "NewCo"
    assert updated.notes == "called"
    assert updated.relation == "referrer"
    assert updated.name == "Ada"


def test_update_contact_rejects_unknown_field(conn: sqlite3.Connection) -> None:
    contact = add_contact(conn, name="Ada")

    with pytest.raises(InvalidInput):
        update_contact(conn, contact.id, bogus="x")

    with pytest.raises(InvalidInput):
        update_contact(conn, contact.id, relation="boss")


def test_delete_contact(conn: sqlite3.Connection) -> None:
    contact = add_contact(conn, name="Ada")

    delete_contact(conn, contact.id)

    assert get_contact(conn, contact.id) is None
    with pytest.raises(NotFound):
        delete_contact(conn, contact.id)


def test_list_contacts_filters(conn: sqlite3.Connection) -> None:
    ada = add_contact(
        conn,
        name="Ada",
        company="Acme",
        role="Recruiter",
        email="ada@acme.com",
        relation="recruiter",
    )
    bob = add_contact(
        conn,
        name="Bob",
        company="acme",
        role="Engineer",
        email="bob@other.com",
        relation="interviewer",
    )
    cara = add_contact(conn, name="Cara", company="Globex")

    total, found = list_contacts(conn, company="ACME")
    assert total == 2
    assert {item.id for item in found} == {ada.id, bob.id}

    total, found = list_contacts(conn, relation="interviewer")
    assert total == 1
    assert [item.id for item in found] == [bob.id]

    total, found = list_contacts(conn, q="bob")
    assert [item.id for item in found] == [bob.id]

    total, found = list_contacts(conn, q="acme.com")
    assert [item.id for item in found] == [ada.id]

    total, found = list_contacts(conn, q="other.com")
    assert [item.id for item in found] == [bob.id]

    total, found = list_contacts(conn, q="Recruiter")
    assert [item.id for item in found] == [ada.id]

    total, found = list_contacts(conn, limit=1, offset=1)
    assert total == 3
    assert [item.id for item in found] == [bob.id]

    assert cara.id not in {item.id for item in found}


def test_link_contact_is_idempotent(conn: sqlite3.Connection) -> None:
    app_id = _application(conn)
    contact = add_contact(conn, name="Ada", relation="recruiter")

    link_contact(conn, app_id, contact.id, actor="you")
    link_contact(conn, app_id, contact.id, actor="you")

    assert _link_rows(conn, app_id, contact.id) == 1
    notes = [event for event in list_events(conn, app_id) if event.type == "note"]
    assert [event.data["text"] for event in notes] == ["Linked contact Ada (recruiter)"]

    total, found = list_contacts(conn, application_id=app_id)
    assert total == 1
    assert [item.id for item in found] == [contact.id]


def test_link_contact_requires_existing_rows(conn: sqlite3.Connection) -> None:
    contact = add_contact(conn, name="Ada")

    with pytest.raises(NotFound):
        link_contact(conn, 999, contact.id, actor="you")

    app_id = _application(conn)
    with pytest.raises(NotFound):
        link_contact(conn, app_id, 999, actor="you")


def test_unlink_contact(conn: sqlite3.Connection) -> None:
    app_id = _application(conn)
    contact = add_contact(conn, name="Ada")
    link_contact(conn, app_id, contact.id, actor="you")

    unlink_contact(conn, app_id, contact.id)

    assert _link_rows(conn, app_id, contact.id) == 0


def test_deleting_contact_cascades_links(conn: sqlite3.Connection) -> None:
    app_id = _application(conn)
    contact = add_contact(conn, name="Ada")
    link_contact(conn, app_id, contact.id, actor="you")
    assert _link_rows(conn, app_id, contact.id) == 1

    delete_contact(conn, contact.id)

    assert _link_rows(conn, app_id, contact.id) == 0
