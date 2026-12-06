"""Merged timeline for jobs and applications."""

from __future__ import annotations

from jso_core import db
from jso_core.errors import NotFound
from jso_match import list_documents

from jobsearchos.adapters import trawl

_KIND_LABELS = {"resume": "Resume", "cover_letter": "Cover letter"}


def for_job(ctx, job_id: str) -> list[dict]:
    entries = _trawl_entries(ctx.conn, job_id)
    entries.extend(_match_entries(ctx.conn, job_id))
    found = db.row(ctx.conn.execute("SELECT id FROM applications WHERE job_id = ?", (job_id,)))
    if found is not None:
        entries.extend(_hunt_entries(ctx.conn, int(found["id"])))
    return _sorted(entries)


def for_application(ctx, app_id: int) -> list[dict]:
    found = db.row(ctx.conn.execute("SELECT job_id FROM applications WHERE id = ?", (app_id,)))
    if found is None:
        raise NotFound(f"application {app_id}")
    job_id = found["job_id"]
    entries = _trawl_entries(ctx.conn, job_id)
    entries.extend(_match_entries(ctx.conn, job_id))
    entries.extend(_hunt_entries(ctx.conn, app_id))
    return _sorted(entries)


def _trawl_entries(conn, job_id: str) -> list[dict]:
    if not trawl.tables_exist(conn):
        return []
    found = db.row(conn.execute("SELECT * FROM jobs WHERE dedup_hash = ?", (job_id,)))
    if found is None:
        return []
    entries = [
        {
            "at": found["scraped_at"],
            "actor": "system",
            "kind": "found",
            "title": f"Found on {found['source']}",
            "data": {"job_id": job_id, "source": found["source"]},
        }
    ]
    if found["closed_at"]:
        entries.append(
            {
                "at": found["closed_at"],
                "actor": "system",
                "kind": "posting_closed",
                "title": "Posting closed",
                "data": {"job_id": job_id},
            }
        )
    return entries


def _match_entries(conn, job_id: str) -> list[dict]:
    found = db.row(conn.execute("SELECT * FROM matches WHERE job_id = ?", (job_id,)))
    entries: list[dict] = []
    if found is not None:
        reasons = found["reasons"]
        summary = reasons.get("summary", "")
        score = found["score"]
        if score is not None:
            title = f"Scored {score}/5"
        elif reasons.get("failed_filters"):
            title = "Filtered out"
        else:
            title = f"Marked {found['verdict']}"
        if summary:
            title = f"{title}: {summary}"
        entries.append(
            {
                "at": found["updated_at"],
                "actor": found["decided_by"],
                "kind": "evaluated",
                "title": title,
                "data": {
                    "job_id": job_id,
                    "score": score,
                    "verdict": found["verdict"],
                    "summary": summary,
                },
            }
        )

    _, documents = list_documents(conn, job_id=job_id, latest_only=False, limit=1000)
    for document in documents:
        label = _KIND_LABELS.get(document.kind, document.kind)
        entries.append(
            {
                "at": document.created_at,
                "actor": "agent" if document.origin == "generated" else "you",
                "kind": "document",
                "title": f"{label} v{document.version} {document.origin}",
                "data": document.to_dict(),
            }
        )
    return entries


def _hunt_entries(conn, app_id: int) -> list[dict]:
    found = db.rows(
        conn.execute(
            "SELECT * FROM events WHERE application_id = ? ORDER BY at ASC, id ASC",
            (app_id,),
        )
    )
    entries: list[dict] = []
    for item in found:
        data = item["data"]
        entries.append(
            {
                "at": item["at"],
                "actor": item["actor"],
                "kind": item["type"],
                "title": _hunt_title(item["type"], data),
                "data": data,
            }
        )
    return entries


def _hunt_title(kind: str, data: dict) -> str:
    text = data.get("text", "")
    if kind == "created":
        status = data.get("status")
        return f"Application created ({status})" if status else "Application created"
    if kind == "status_change":
        return f"Status: {data.get('from')} → {data.get('to')}"
    if kind == "note":
        return f"Note: {text}" if text else "Note"
    if kind == "email":
        return f"Email: {text}" if text else "Email"
    if kind == "call":
        return f"Call: {text}" if text else "Call"
    if kind == "interview":
        return f"Interview: {text}" if text else "Interview"
    if kind == "posting_closed":
        return "Posting closed"
    if kind == "documents_changed":
        return "Documents changed"
    if kind == "prep_created":
        stage = data.get("stage")
        return f"Prep created ({stage})" if stage else "Prep created"
    if kind == "offer_saved":
        return "Offer saved"
    if kind == "followup_due":
        return "Follow-up due"
    if kind == "autofill":
        return "Autofilled application form"
    return kind.replace("_", " ").capitalize()


def _sorted(entries: list[dict]) -> list[dict]:
    return sorted(entries, key=lambda entry: entry["at"], reverse=True)
