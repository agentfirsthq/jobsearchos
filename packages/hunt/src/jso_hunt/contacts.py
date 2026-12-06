"""Contact records, filters and application links."""

import sqlite3
from typing import Any

from jso_core.clock import now
from jso_core.db import row, rows, transaction
from jso_core.errors import InvalidInput, NotFound

from jso_hunt.store import Contact, add_event, get_application

RELATIONS: frozenset[str] = frozenset({"recruiter", "referrer", "interviewer", "hiring_manager", "other"})
_WRITABLE = frozenset({"company", "name", "role", "email", "link", "relation", "notes"})


def add_contact(
    conn: sqlite3.Connection,
    *,
    name: str,
    company: str | None = None,
    role: str | None = None,
    email: str | None = None,
    link: str | None = None,
    relation: str = "other",
    notes: str = "",
) -> Contact:
    _check_relation(relation)
    stamp = now()
    with transaction(conn):
        cur = conn.execute(
            """
            INSERT INTO contacts (company, name, role, email, link, relation, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (company, name, role, email, link, relation, notes, stamp, stamp),
        )
        return _require_contact(conn, int(cur.lastrowid))


def update_contact(conn: sqlite3.Connection, contact_id: int, **fields: Any) -> Contact:
    unknown = set(fields) - _WRITABLE
    if unknown:
        raise InvalidInput(f"unknown contact field: {sorted(unknown)[0]}")
    if "relation" in fields:
        _check_relation(fields["relation"])

    with transaction(conn):
        _require_contact(conn, contact_id)
        if fields:
            assignments = ", ".join(f"{column} = ?" for column in fields)
            conn.execute(
                f"UPDATE contacts SET {assignments}, updated_at = ? WHERE id = ?",
                [*fields.values(), now(), contact_id],
            )
        return _require_contact(conn, contact_id)


def delete_contact(conn: sqlite3.Connection, contact_id: int) -> None:
    with transaction(conn):
        _require_contact(conn, contact_id)
        conn.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))


def get_contact(conn: sqlite3.Connection, contact_id: int) -> Contact | None:
    found = row(conn.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)))
    return None if found is None else _contact(found)


def list_contacts(
    conn: sqlite3.Connection,
    *,
    company: str | None = None,
    relation: str | None = None,
    q: str = "",
    application_id: int | None = None,
    limit: int = 200,
    offset: int = 0,
) -> tuple[int, list[Contact]]:
    where: list[str] = []
    params: list[Any] = []
    if company is not None:
        where.append("c.company = ? COLLATE NOCASE")
        params.append(company)
    if relation is not None:
        where.append("c.relation = ?")
        params.append(relation)
    if q:
        like = f"%{q}%"
        where.append("(c.name LIKE ? OR c.company LIKE ? OR c.role LIKE ? OR c.email LIKE ?)")
        params.extend([like, like, like, like])
    if application_id is not None:
        where.append("ac.application_id = ?")
        params.append(application_id)

    join = " JOIN application_contacts ac ON ac.contact_id = c.id" if application_id is not None else ""
    clause = f" WHERE {' AND '.join(where)}" if where else ""

    total_row = row(conn.execute(f"SELECT COUNT(*) AS n FROM contacts c{join}{clause}", params))
    total = 0 if total_row is None else int(total_row["n"])
    found = rows(
        conn.execute(
            f"SELECT c.* FROM contacts c{join}{clause} ORDER BY c.name COLLATE NOCASE ASC, c.id ASC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        )
    )
    return total, [_contact(item) for item in found]


def link_contact(conn: sqlite3.Connection, app_id: int, contact_id: int, *, actor: str) -> None:
    with transaction(conn):
        if get_application(conn, app_id) is None:
            raise NotFound(f"application {app_id}")
        contact = _require_contact(conn, contact_id)
        existing = row(
            conn.execute(
                "SELECT 1 AS linked FROM application_contacts WHERE application_id = ? AND contact_id = ?",
                (app_id, contact_id),
            )
        )
        if existing is not None:
            return
        conn.execute(
            "INSERT INTO application_contacts (application_id, contact_id) VALUES (?, ?)",
            (app_id, contact_id),
        )
        add_event(
            conn,
            app_id,
            "note",
            actor,
            {"text": f"Linked contact {contact.name} ({contact.relation})"},
        )


def unlink_contact(conn: sqlite3.Connection, app_id: int, contact_id: int) -> None:
    with transaction(conn):
        conn.execute(
            "DELETE FROM application_contacts WHERE application_id = ? AND contact_id = ?",
            (app_id, contact_id),
        )


def _contact(found: dict[str, Any]) -> Contact:
    return Contact(
        id=found["id"],
        company=found["company"],
        name=found["name"],
        role=found["role"],
        email=found["email"],
        link=found["link"],
        relation=found["relation"],
        notes=found["notes"],
        created_at=found["created_at"],
        updated_at=found["updated_at"],
    )


def _require_contact(conn: sqlite3.Connection, contact_id: int) -> Contact:
    found = get_contact(conn, contact_id)
    if found is None:
        raise NotFound(f"contact {contact_id}")
    return found


def _check_relation(relation: str) -> None:
    if relation not in RELATIONS:
        raise InvalidInput(f"unknown relation: {relation}")
