"""Command-menu search and the derived companies list."""

from __future__ import annotations

from collections import Counter

import jso_hunt
from jso_core import db
from jso_core.errors import InvalidInput

from jobsearchos.adapters import trawl

_STATUS_ORDER = (
    "draft",
    "applied",
    "screening",
    "interview",
    "final",
    "offer",
    "accepted",
    "rejected",
    "withdrawn",
    "ghosted",
)


def search(ctx, q: str, *, per_type: int = 5) -> dict:
    return {
        "jobs": _search_jobs(ctx, q, per_type),
        "applications": _search_applications(ctx, q, per_type),
        "contacts": _search_contacts(ctx, q, per_type),
        "companies": _search_companies(ctx, q, per_type),
        "documents": _search_documents(ctx, q, per_type),
    }


def companies(ctx, *, filter: str | None = None, q: str = "", limit: int = 200, offset: int = 0) -> dict:
    if filter not in (None, "applied", "hiring"):
        raise InvalidInput(f"unknown companies filter: {filter}")

    info: dict[str, dict] = {}

    def bucket(key: str) -> dict:
        return info.setdefault(
            key,
            {"spellings": Counter(), "open_jobs": 0, "applications": Counter(), "contacts": 0, "last": None},
        )

    for key, (display, count) in trawl.open_jobs_by_company(ctx.conn).items():
        norm = _key(key)
        item = bucket(norm)
        item["spellings"][display] += count
        item["open_jobs"] += count

    for found in db.rows(
        ctx.conn.execute(
            """
            SELECT lower(trim(company)) AS key, company AS spelling, status,
                   COUNT(*) AS n, MAX(updated_at) AS last
            FROM applications
            WHERE company IS NOT NULL AND trim(company) <> ''
            GROUP BY 1, 2, 3
            """
        )
    ):
        item = bucket(_key(found["key"]))
        item["spellings"][found["spelling"]] += int(found["n"])
        item["applications"][found["status"]] += int(found["n"])
        item["last"] = _newest(item["last"], found["last"])

    for found in db.rows(
        ctx.conn.execute(
            """
            SELECT lower(trim(company)) AS key, company AS spelling,
                   COUNT(*) AS n, MAX(updated_at) AS last
            FROM contacts
            WHERE company IS NOT NULL AND trim(company) <> ''
            GROUP BY 1, 2
            """
        )
    ):
        item = bucket(_key(found["key"]))
        item["spellings"][found["spelling"]] += int(found["n"])
        item["contacts"] += int(found["n"])
        item["last"] = _newest(item["last"], found["last"])

    if trawl.tables_exist(ctx.conn):
        for found in db.rows(
            ctx.conn.execute(
                """
                SELECT lower(trim(company)) AS key, MAX(trim(company)) AS spelling,
                       MAX(COALESCE(last_seen_at, scraped_at)) AS last
                FROM jobs
                WHERE company IS NOT NULL AND trim(company) <> ''
                GROUP BY 1
                """
            )
        ):
            item = bucket(_key(found["key"]))
            if not item["spellings"]:
                item["spellings"][found["spelling"]] += 1
            item["last"] = _newest(item["last"], found["last"])

    items: list[dict] = []
    for key, item in info.items():
        name = item["spellings"].most_common(1)[0][0] if item["spellings"] else key
        applications = _status_counts(item["applications"])
        if filter == "applied" and not applications:
            continue
        if filter == "hiring" and item["open_jobs"] <= 0:
            continue
        if q and q.casefold() not in name.casefold():
            continue
        items.append(
            {
                "name": name,
                "open_jobs": item["open_jobs"],
                "applications": applications,
                "contacts": item["contacts"],
                "last_activity": item["last"],
            }
        )

    items.sort(key=lambda entry: entry["name"].casefold())
    return {"total": len(items), "items": items[offset : offset + limit]}


def _search_jobs(ctx, q: str, per_type: int) -> list[dict]:
    _, found = trawl.search(ctx.conn, q=q, limit=per_type)
    return [
        {
            "type": "job",
            "id": item["id"],
            "title": item["title"],
            "subtitle": _join(item.get("company"), item.get("location"), item.get("source")),
        }
        for item in found
    ]


def _search_applications(ctx, q: str, per_type: int) -> list[dict]:
    like = f"%{q}%"
    found = db.rows(
        ctx.conn.execute(
            """
            SELECT * FROM applications
            WHERE title LIKE ? OR company LIKE ?
            ORDER BY updated_at DESC, id DESC
            LIMIT ?
            """,
            (like, like, per_type),
        )
    )
    return [
        {
            "type": "application",
            "id": int(item["id"]),
            "title": item["title"],
            "subtitle": _join(item.get("company"), item.get("status")),
        }
        for item in found
    ]


def _search_contacts(ctx, q: str, per_type: int) -> list[dict]:
    _, contacts = jso_hunt.list_contacts(ctx.conn, q=q, limit=per_type)
    return [
        {
            "type": "contact",
            "id": contact.id,
            "title": contact.name,
            "subtitle": _join(contact.company, contact.role, contact.email),
        }
        for contact in contacts
    ]


def _search_companies(ctx, q: str, per_type: int) -> list[dict]:
    found = companies(ctx, q=q, limit=per_type)
    return [
        {
            "type": "company",
            "id": item["name"],
            "title": item["name"],
            "subtitle": f"{item['open_jobs']} open jobs",
        }
        for item in found["items"]
    ]


def _search_documents(ctx, q: str, per_type: int) -> list[dict]:
    like = f"%{q}%"
    found = db.rows(
        ctx.conn.execute(
            """
            SELECT d.id, d.job_id, d.kind, d.version, m.title, m.company
            FROM documents d
            LEFT JOIN matches m ON m.job_id = d.job_id
            WHERE m.title LIKE ? OR m.company LIKE ? OR d.job_id LIKE ?
            ORDER BY d.created_at DESC, d.id DESC
            LIMIT ?
            """,
            (like, like, like, per_type),
        )
    )
    return [
        {
            "type": "document",
            "id": int(item["id"]),
            "title": item["title"] or item["job_id"],
            "subtitle": _join(_document_kind(item["kind"]), f"v{item['version']}"),
        }
        for item in found
    ]


def _document_kind(kind: str) -> str:
    return "Resume" if kind == "resume" else "Cover letter"


def _status_counts(counts: Counter) -> dict[str, int]:
    return {status: counts[status] for status in _STATUS_ORDER if counts.get(status)}


def _key(company: str) -> str:
    return company.casefold().strip()


def _newest(current: str | None, candidate: str | None) -> str | None:
    if candidate is None:
        return current
    if current is None:
        return candidate
    return max(current, candidate)


def _join(*values: str | None) -> str:
    return " · ".join(str(value) for value in values if value)
