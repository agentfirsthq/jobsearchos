"""Command-menu search, the derived companies list and researched company facts."""

from __future__ import annotations

from collections import Counter

import jso_hunt
from jso_core import db
from jso_core.clock import now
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
COMPANY_FIELDS = ("website", "size", "funding", "hq", "linkedin", "summary")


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

    researched = {found.pop("key"): found for found in db.rows(ctx.conn.execute("SELECT * FROM companies"))}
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
                "info": researched.get(key),
            }
        )

    items.sort(key=lambda entry: entry["name"].casefold())
    return {"total": len(items), "items": items[offset : offset + limit]}


def company_info(ctx, name: str) -> dict | None:
    found = db.row(ctx.conn.execute("SELECT * FROM companies WHERE key = ?", (_key(name),)))
    if found is not None:
        del found["key"]
    return found


def save_company(ctx, name: str, facts: dict[str, str], sources: dict[str, str]) -> dict:
    """Replace what is known about a company. Every fact needs the URL it was read from."""
    if not _key(name):
        raise InvalidInput("name is required")
    facts = {field: value.strip() for field, value in facts.items() if value and value.strip()}
    unknown = sorted(set(facts) - set(COMPANY_FIELDS))
    if unknown:
        raise InvalidInput(f"unknown company fields: {', '.join(unknown)}")
    sources = {field: str(url).strip() for field, url in sources.items() if field in facts}
    unsourced = sorted(field for field in facts if not _is_url(sources.get(field, "")))
    if unsourced:
        raise InvalidInput(f"sources needs an http(s) URL for: {', '.join(unsourced)}")
    for field in ("website", "linkedin"):
        if field in facts and not _is_url(facts[field]):
            raise InvalidInput(f"{field} must be an http(s) URL")
    values = (_key(name), name.strip(), *(facts.get(field) for field in COMPANY_FIELDS), db.dumps(sources), now())
    ctx.conn.execute(f"INSERT OR REPLACE INTO companies VALUES ({', '.join('?' * len(values))})", values)
    return company_info(ctx, name)


def company_queue(ctx, *, limit: int = 20) -> dict:
    """Companies not researched yet: ones you applied to or shortlisted first, then by open jobs."""
    shortlisted = {
        _key(found["company"])
        for found in db.rows(ctx.conn.execute("SELECT company FROM matches WHERE verdict = 'shortlist'"))
        if found["company"]
    }
    pending = [item for item in companies(ctx, limit=100_000)["items"] if item["info"] is None]
    pending.sort(key=lambda item: (not (item["applications"] or _key(item["name"]) in shortlisted), -item["open_jobs"]))
    return {
        "total": len(pending),
        "items": [{"name": item["name"], "open_jobs": item["open_jobs"]} for item in pending[:limit]],
    }


def _is_url(value: str) -> bool:
    return value.startswith(("http://", "https://")) and " " not in value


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
