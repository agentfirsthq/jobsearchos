"""Application services: every user-facing action, one function each."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Collection
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

import jso_hunt
import jso_match
from jso_core import db
from jso_core.clock import add_days, now, parse
from jso_core.errors import InvalidInput, NotFound
from jso_core.profile import Profile, save_profile
from jso_core.records import Event, JobRecord, Salary

from jobsearchos import tasks, timeline, views, wiring
from jobsearchos.adapters import trawl
from jobsearchos.bootstrap import Ctx

log = logging.getLogger(__name__)
_VERDICTS = ("shortlist", "later", "reject")

_PREP_STAGES = ("screening", "interview", "final")
_OFFER_FIELDS = frozenset({"base", "bonus", "equity", "currency", "benefits", "deadline", "notes"})
_CONTACT_FIELDS = frozenset({"company", "name", "role", "email", "link", "relation", "notes"})


# jobs


def jobs_list(ctx: Ctx, *, view_id: int | None = None, **filters: Any) -> dict:
    merged: dict[str, Any] = {}
    if view_id is not None:
        view = views.get_view(ctx, view_id)
        if view is None:
            raise NotFound(f"view {view_id}")
        config = view["config"]
        merged.update(config.get("filters") or {})
        if config.get("sort") and filters.get("sort") is None:
            merged["sort"] = config["sort"]
    merged.update({key: value for key, value in filters.items() if value is not None})

    total, items = trawl.search(ctx.conn, **merged)
    if items:
        _attach_job_relations(ctx, items)
    return {"total": total, "items": items}


def job_detail(ctx: Ctx, job_id: str) -> dict:
    job = _job_dict(ctx.conn, job_id)
    if job is None:
        raise NotFound(f"job {job_id}")
    match = jso_match.get_match(ctx.conn, job_id)
    _, documents = jso_match.list_documents(ctx.conn, job_id=job_id, limit=100)
    _, applications = _list_applications(ctx.conn, job_ids=[job_id], limit=1)
    market = _market_for_job(ctx, job_id)
    return {
        "job": job,
        "match": None if match is None else match.to_dict(),
        "documents": [document.to_dict() for document in documents],
        "application": None if not applications else applications[0].to_dict(),
        "market": None if market is None else asdict(market),
    }


def _job_dict(conn: sqlite3.Connection, job_id: str) -> dict | None:
    found = trawl.get_job_meta(conn, job_id)
    if found is None:
        return None
    record = trawl.get_job(conn, job_id)
    found["description"] = None if record is None else record.description
    return found


def _attach_job_relations(ctx: Ctx, items: list[dict]) -> None:
    job_ids = [str(item["id"]) for item in items]
    placeholders = _placeholders(len(job_ids))
    matches = db.rows(
        ctx.conn.execute(
            f"SELECT job_id, score, verdict, stage, profile_hash FROM matches WHERE job_id IN ({placeholders})",
            job_ids,
        )
    )
    matches_by_id = {str(item["job_id"]): item for item in matches}
    applications = db.rows(
        ctx.conn.execute(
            f"SELECT id, job_id, status FROM applications WHERE job_id IN ({placeholders})",
            job_ids,
        )
    )
    applications_by_id = {str(item["job_id"]): item for item in applications}
    profile_hash = ctx.profile().hash
    for item in items:
        match = matches_by_id.get(str(item["id"]))
        item["match"] = (
            None
            if match is None
            else {
                "score": match["score"],
                "verdict": match["verdict"],
                "stale": match["stage"] != "manual" and match["profile_hash"] != profile_hash,
            }
        )
        application = applications_by_id.get(str(item["id"]))
        item["application"] = (
            None if application is None else {"id": int(application["id"]), "status": application["status"]}
        )


# match


def evaluate(ctx: Ctx, job_id: str, *, force: bool = False) -> dict:
    job = trawl.get_job(ctx.conn, job_id)
    if job is None:
        raise NotFound(f"job {job_id}")
    match, events = jso_match.evaluate(
        ctx.conn,
        job,
        ctx.profile(),
        ctx.llm(),
        actor=ctx.actor,
        force=force,
    )
    _dispatch(ctx, events)
    return match.to_dict()


def evaluate_new(ctx: Ctx, run_id: int) -> dict:
    jobs = trawl.new_open_jobs(
        ctx.conn,
        run_id,
        min_prefilter=ctx.cfg.match.prefilter_min,
        limit=ctx.cfg.match.per_run * 2,
    )
    stats, events = jso_match.evaluate_many(
        ctx.conn,
        jobs,
        ctx.profile(),
        ctx.llm(),
        limit=ctx.cfg.match.per_run,
        actor=ctx.actor,
    )
    _dispatch(ctx, events)
    wiring.flush_shortlist(ctx)
    return {
        "evaluated": stats.evaluated,
        "filtered": stats.filtered,
        "skipped": stats.skipped,
        "failed": stats.failed,
        "stopped_early": stats.stopped_early,
    }


def set_verdict(ctx: Ctx, job_ids: list[str], verdict: str, note: str = "") -> dict:
    if verdict not in _VERDICTS:
        raise InvalidInput(f"verdict must be one of {', '.join(_VERDICTS)}")
    metas: dict[str, dict | None] = {}
    for job_id in job_ids:
        metas[job_id] = trawl.get_job_meta(ctx.conn, job_id)
        if metas[job_id] is None and jso_match.get_match(ctx.conn, job_id) is None:
            raise NotFound(f"job {job_id}")
    events: list[Event] = []
    with db.transaction(ctx.conn):
        for job_id, meta in metas.items():
            _, found = jso_match.set_verdict(
                ctx.conn,
                job_id,
                verdict,
                actor=ctx.actor,
                note=note,
                title=None if meta is None else meta["title"],
                company=None if meta is None else meta["company"],
                profile_hash=ctx.profile().hash,
            )
            events.extend(found)
    _dispatch(ctx, events)
    return {"updated": len(metas)}


def shortlist(
    ctx: Ctx,
    *,
    view_id: int | None = None,
    verdict: str | None = "shortlist",
    min_score: int | None = None,
    stale: bool | None = None,
    has_application: bool | None = None,
    has_resume: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    merged: dict[str, Any] = {}
    if view_id is not None:
        view = views.get_view(ctx, view_id)
        if view is None:
            raise NotFound(f"view {view_id}")
        merged.update(view["config"].get("filters") or {})
    if not (view_id is not None and "verdict" in merged and verdict == "shortlist"):
        merged["verdict"] = verdict
    if min_score is not None:
        merged["min_score"] = min_score
    if stale is not None:
        merged["stale"] = stale
    if has_application is not None:
        merged["has_application"] = has_application
    if has_resume is not None:
        merged["has_resume"] = has_resume

    wanted_verdict = merged.get("verdict")
    wanted_min_score = merged.get("min_score")
    if isinstance(wanted_verdict, (list, tuple)):
        matches = []
        seen: set[str] = set()
        for item in wanted_verdict:
            _, found = jso_match.list_matches(ctx.conn, verdict=item, min_score=wanted_min_score, limit=-1)
            for match in found:
                if match.job_id not in seen:
                    seen.add(match.job_id)
                    matches.append(match)
    else:
        _, matches = jso_match.list_matches(ctx.conn, verdict=wanted_verdict, min_score=wanted_min_score, limit=-1)

    if not matches:
        return {"total": 0, "items": []}

    job_ids = [match.job_id for match in matches]
    placeholders = _placeholders(len(job_ids))
    applications = db.rows(
        ctx.conn.execute(
            f"SELECT id, job_id, status FROM applications WHERE job_id IN ({placeholders})",
            job_ids,
        )
    )
    applications_by_id = {str(item["job_id"]): item for item in applications}
    resume_jobs = {
        str(item["job_id"])
        for item in db.rows(
            ctx.conn.execute(
                f"SELECT DISTINCT job_id FROM documents WHERE kind = 'resume' AND job_id IN ({placeholders})",
                job_ids,
            )
        )
    }
    jobs = trawl.jobs_by_ids(ctx.conn, job_ids)
    profile_hash = ctx.profile().hash
    wanted_stale = _as_bool(merged.get("stale"))
    wanted_app = _as_bool(merged.get("has_application"))
    wanted_resume = _as_bool(merged.get("has_resume"))

    items: list[dict] = []
    for match in matches:
        item = match.to_dict()
        job = jobs.get(match.job_id) or {}
        application = applications_by_id.get(match.job_id)
        item.update(
            {
                "url": job.get("url"),
                "location": job.get("location"),
                "remote_type": job.get("remote_type"),
                "salary_min": job.get("salary_min"),
                "salary_max": job.get("salary_max"),
                "salary_currency": job.get("salary_currency"),
                "open": job.get("closed_at") is None if job else False,
                "ghost": job.get("ghost") or [],
                "application": None
                if application is None
                else {"id": int(application["id"]), "status": application["status"]},
                "has_application": application is not None,
                "has_resume": match.job_id in resume_jobs,
                "stale": match.is_stale(profile_hash),
            }
        )
        if wanted_stale is not None and item["stale"] is not wanted_stale:
            continue
        if wanted_app is not None and item["has_application"] is not wanted_app:
            continue
        if wanted_resume is not None and item["has_resume"] is not wanted_resume:
            continue
        items.append(item)

    items.sort(key=lambda item: (item["score"] is None, -(item["score"] or 0)))
    return {"total": len(items), "items": items[offset : offset + limit]}


def reevaluate_stale(ctx: Ctx, *, verdicts: tuple[str, ...] = ("shortlist", "later")) -> dict:
    profile_hash = ctx.profile().hash
    queued = 0
    for verdict in verdicts:
        _, matches = jso_match.list_matches(ctx.conn, verdict=verdict, limit=-1)
        for match in matches:
            if not match.is_stale(profile_hash):
                continue
            tasks.enqueue(
                ctx,
                "evaluate",
                subject=f"match:{match.job_id}",
                payload={"job_id": match.job_id, "force": True},
            )
            queued += 1
    return {"queued": queued}


def tailor(ctx: Ctx, job_id: str, kind: str) -> dict:
    job = _job_for_job(ctx, job_id)
    document, events = jso_match.tailor(
        ctx.conn,
        job,
        ctx.profile(),
        ctx.llm(),
        kind,
        docs_dir=ctx.cfg.docs_dir,
        actor=ctx.actor,
    )
    _dispatch(ctx, events)
    return document.to_dict()


def tailor_async(ctx: Ctx, job_id: str, kind: str) -> dict:
    task = tasks.enqueue(
        ctx,
        "tailor",
        subject=f"job:{job_id}:{kind}",
        payload={"job_id": job_id, "kind": kind},
    )
    return {"task": task}


def documents(
    ctx: Ctx,
    *,
    job_id: str | None = None,
    kind: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict:
    total, found = jso_match.list_documents(ctx.conn, job_id=job_id, kind=kind, limit=limit, offset=offset)
    items: list[dict] = []
    for document in found:
        item = document.to_dict()
        item.pop("source_md", None)
        items.append(item)
    return {"total": total, "items": items}


def document(ctx: Ctx, doc_id: int) -> dict:
    found = jso_match.get_document(ctx.conn, doc_id)
    if found is None:
        raise NotFound(f"document {doc_id}")
    return _document_payload(found)


def save_document(ctx: Ctx, doc_id: int, source_md: str) -> dict:
    found, events = jso_match.save_edit(
        ctx.conn,
        doc_id,
        source_md,
        ctx.profile(),
        docs_dir=ctx.cfg.docs_dir,
        actor=ctx.actor,
    )
    _dispatch(ctx, events)
    return _document_payload(found)


def _document_payload(document: jso_match.Document) -> dict:
    item = document.to_dict()
    item["pdf_url"] = f"/api/documents/{document.id}/pdf" if document.pdf_path else None
    return item


# hunt


def applications(
    ctx: Ctx,
    *,
    status: str | None = "active",
    company: str | None = None,
    sort: str = "updated",
    limit: int = 200,
    offset: int = 0,
) -> dict:
    if sort not in _APPLICATION_ORDER:
        raise InvalidInput(f"unknown applications sort: {sort}")
    total, found = _list_applications(
        ctx.conn,
        statuses=_statuses(status),
        company=company,
        order=_APPLICATION_ORDER[sort],
        limit=limit,
        offset=offset,
    )
    return {"total": total, "items": [application.to_dict() for application in found]}


def application_detail(ctx: Ctx, app_id: int) -> dict:
    application = _require_application(ctx, app_id)
    prep: list[dict] = []
    for stage in _PREP_STAGES:
        found = jso_hunt.latest_prep(ctx.conn, app_id, stage)
        if found is not None:
            prep.append(found.to_dict())
    offer = db.row(
        ctx.conn.execute(
            "SELECT * FROM offers WHERE application_id = ? ORDER BY updated_at DESC, id DESC LIMIT 1",
            (app_id,),
        )
    )
    _, contacts = jso_hunt.list_contacts(ctx.conn, application_id=app_id, limit=-1)
    documents: list[dict] = []
    for doc_id in application.document_ids:
        found = jso_match.get_document(ctx.conn, doc_id)
        if found is not None:
            documents.append(found.to_dict())
    market = _market_for_app(ctx, app_id)
    return {
        "application": application.to_dict(),
        "timeline": timeline.for_application(ctx, app_id),
        "prep": prep,
        "offer": offer,
        "contacts": [contact.to_dict() for contact in contacts],
        "documents": documents,
        "job": _job_dict(ctx.conn, application.job_id),
        "market": None if market is None else asdict(market),
    }


def apply(
    ctx: Ctx,
    job_id: str,
    *,
    status: str = "draft",
    channel: str = "site",
    document_ids: list[int] | None = None,
    notes: str = "",
) -> dict:
    job = trawl.get_job(ctx.conn, job_id)
    if job is None:
        raise NotFound(f"job {job_id}")
    if document_ids is None:
        document_ids = _latest_document_ids(ctx.conn, job_id)
    application, events = jso_hunt.create_application(
        ctx.conn,
        job,
        actor=ctx.actor,
        status=status,
        channel=channel,
        document_ids=document_ids,
        notes=notes,
    )
    _dispatch(ctx, events)
    return application.to_dict()


def update_application(ctx: Ctx, app_id: int, **fields: Any) -> dict:
    updates = dict(fields)
    status = updates.pop("status", None)
    note = updates.pop("note", None)
    events: list[Event] = []
    with db.transaction(ctx.conn):
        if status is not None:
            _, events = jso_hunt.set_status(
                ctx.conn,
                app_id,
                status,
                actor=ctx.actor,
                note=str(note or ""),
                follow_up_days=ctx.cfg.hunt.follow_up_days,
            )
        if updates:
            _update_application_fields(ctx, app_id, updates)
        if note is not None and status is None:
            jso_hunt.log(ctx.conn, app_id, "note", str(note), actor=ctx.actor)
    _dispatch(ctx, events)
    return _require_application(ctx, app_id).to_dict()


def _update_application_fields(ctx: Ctx, app_id: int, updates: dict[str, Any]) -> None:
    document_ids = updates.pop("document_ids", None)
    if set(updates) == {"next_action_at"} and updates["next_action_at"]:
        jso_hunt.snooze(ctx.conn, app_id, str(updates["next_action_at"]), actor=ctx.actor)
        updates.clear()
    if updates or document_ids is not None:
        jso_hunt.update_application(
            ctx.conn,
            app_id,
            actor=ctx.actor,
            channel=updates.get("channel"),
            notes=updates.get("notes"),
            next_action=updates.get("next_action"),
            next_action_at=updates.get("next_action_at"),
            clear_next_action=bool(updates.get("clear_next_action", False)),
            document_ids=None if document_ids is None else list(document_ids),
        )


def log_event(ctx: Ctx, app_id: int, type: str, text: str, **extra: Any) -> dict:
    entry = jso_hunt.log(
        ctx.conn,
        app_id,
        type,
        text,
        actor=ctx.actor,
        extra=extra or None,
    )
    return entry.to_dict()


def delete_application(ctx: Ctx, app_id: int) -> None:
    jso_hunt.delete_application(ctx.conn, app_id)


def prep(ctx: Ctx, app_id: int, stage: str | None = None) -> dict:
    application = _require_application(ctx, app_id)
    chosen = stage or (application.status if application.status in _PREP_STAGES else "interview")
    job = _job_for_application(ctx, application)
    found, events = jso_hunt.build_prep(
        ctx.conn,
        app_id,
        job,
        ctx.profile(),
        ctx.llm(),
        chosen,
        actor=ctx.actor,
    )
    _dispatch(ctx, events)
    return found.to_dict()


def prep_async(ctx: Ctx, app_id: int, stage: str | None = None) -> dict:
    task = tasks.enqueue(
        ctx,
        "prep",
        subject=f"application:{app_id}:{stage or 'auto'}",
        payload={"app_id": app_id, "stage": stage},
    )
    return {"task": task}


def save_offer(ctx: Ctx, app_id: int, **fields: Any) -> dict:
    values = {key: value for key, value in fields.items() if key in _OFFER_FIELDS}
    offer, events = jso_hunt.save_offer(ctx.conn, app_id, actor=ctx.actor, **values)
    _dispatch(ctx, events)
    return offer.to_dict()


def compare_offers(ctx: Ctx, app_ids: list[int] | None = None) -> list[dict]:
    ids = app_ids
    if ids is None:
        ids = [int(item["application_id"]) for item in db.rows(ctx.conn.execute("SELECT application_id FROM offers"))]
    market = {}
    for app_id in ids:
        stats = _market_for_app(ctx, app_id)
        if stats is not None:
            market[app_id] = stats
    return jso_hunt.compare(ctx.conn, ids, market)


def counter(ctx: Ctx, app_id: int, target: int | None = None) -> dict:
    application = _require_application(ctx, app_id)
    _job_for_application(ctx, application)
    text = jso_hunt.draft_counter(
        ctx.conn,
        app_id,
        ctx.llm(),
        ctx.profile(),
        market=_market_for_app(ctx, app_id),
        target=target,
    )
    return {"text": text}


def autofill(ctx: Ctx, app_id: int) -> dict:
    application = _require_application(ctx, app_id)
    job = trawl.get_job(ctx.conn, application.job_id)
    url = (None if job is None else job.url) or application.url
    if not url:
        raise InvalidInput(f"application {app_id} has no posting URL")
    _, found = jso_match.list_documents(ctx.conn, job_id=application.job_id, limit=100)
    resume = _latest_kind(found, "resume")
    cover = _latest_kind(found, "cover_letter")
    result = jso_hunt.prepare(
        url,
        ctx.profile().contact,
        resume_pdf=_pdf_path(ctx, resume),
        cover_letter_pdf=_pdf_path(ctx, cover),
        cover_letter_text=None,
    )
    payload = _fill_payload(result)
    jso_hunt.log(
        ctx.conn,
        app_id,
        "autofill",
        "Autofilled application form",
        actor=ctx.actor,
        extra=payload,
    )
    if payload.get("submitted"):
        _, events = jso_hunt.set_status(
            ctx.conn, app_id, "applied", actor=ctx.actor, follow_up_days=ctx.cfg.hunt.follow_up_days
        )
        _dispatch(ctx, events)
    return payload


def contacts(ctx: Ctx, **filters: Any) -> dict:
    total, found = jso_hunt.list_contacts(ctx.conn, **filters)
    return {"total": total, "items": [contact.to_dict() for contact in found]}


def contact(ctx: Ctx, contact_id: int) -> dict:
    found = jso_hunt.get_contact(ctx.conn, contact_id)
    if found is None:
        raise NotFound(f"contact {contact_id}")
    linked = ctx.conn.execute(
        "SELECT application_id FROM application_contacts WHERE contact_id = ? ORDER BY application_id",
        (contact_id,),
    )
    applications = [_require_application(ctx, int(row["application_id"])).to_dict() for row in linked]
    return {**found.to_dict(), "applications": applications}


def add_contact(ctx: Ctx, **fields: Any) -> dict:
    values = {key: value for key, value in fields.items() if key in _CONTACT_FIELDS}
    if not str(values.get("name") or "").strip():
        raise InvalidInput("contact name is required")
    found = jso_hunt.add_contact(ctx.conn, **values)
    return found.to_dict()


def update_contact(ctx: Ctx, contact_id: int, **fields: Any) -> dict:
    values = {key: value for key, value in fields.items() if key in _CONTACT_FIELDS}
    found = jso_hunt.update_contact(ctx.conn, contact_id, **values)
    return found.to_dict()


def delete_contact(ctx: Ctx, contact_id: int) -> None:
    jso_hunt.delete_contact(ctx.conn, contact_id)


def link_contact(ctx: Ctx, app_id: int, contact_id: int) -> None:
    jso_hunt.link_contact(ctx.conn, app_id, contact_id, actor=ctx.actor)


# os


def today(ctx: Ctx) -> dict:
    due = [application.to_dict() for application in jso_hunt.due(ctx.conn)]
    _, active = _list_applications(ctx.conn, statuses=jso_hunt.ACTIVE, limit=-1)
    _, interviews = _list_applications(ctx.conn, statuses=frozenset({"interview", "final"}), limit=-1)
    interview_items = [
        {
            **application.to_dict(),
            "latest_interview": db.row(
                ctx.conn.execute(
                    """
                    SELECT * FROM events
                    WHERE application_id = ? AND type = 'interview'
                    ORDER BY at DESC, id DESC
                    LIMIT 1
                    """,
                    (application.id,),
                )
            ),
        }
        for application in interviews
    ]

    cutoff_shortlist = add_days(now(), -3)
    applied_ids = {str(item["job_id"]) for item in db.rows(ctx.conn.execute("SELECT job_id FROM applications"))}
    _, shortlisted = jso_match.list_matches(ctx.conn, verdict="shortlist", limit=-1)
    new_shortlist = [
        match.to_dict()
        for match in shortlisted
        if match.job_id not in applied_ids and parse(match.created_at) >= parse(cutoff_shortlist)
    ]

    due_ids = {item["id"] for item in due}
    _, drafts = _list_applications(ctx.conn, statuses=frozenset({"draft"}), limit=-1)
    ready = [application.to_dict() for application in drafts if application.id not in due_ids]

    cutoff_closed = add_days(now(), -7)
    closed_postings = [
        application.to_dict()
        for application in active
        if application.posting_closed_at is not None and parse(application.posting_closed_at) >= parse(cutoff_closed)
    ]

    return {
        "ready": ready,
        "due": due,
        "interviews": interview_items,
        "new_shortlist": new_shortlist,
        "closed_postings": closed_postings,
        "tasks": _task_counts(ctx.conn),
        "counts": _status_counts(ctx.conn),
    }


def trawl_run(ctx: Ctx) -> dict:
    task = tasks.enqueue(ctx, "trawl_run", subject="trawl")
    return {"task": task}


def profile_get(ctx: Ctx) -> dict:
    return _profile_payload(ctx.profile())


def profile_save(ctx: Ctx, **parts: Any) -> dict:
    unknown = set(parts) - {"about_md", "resume_md", "filters", "contact"}
    if unknown:
        raise InvalidInput(f"unknown profile field: {sorted(unknown)[0]}")
    values = {key: value for key, value in parts.items() if value is not None}
    profile = save_profile(ctx.cfg.root / "config", **values)
    return _profile_payload(profile)


# helpers


def _dispatch(ctx: Ctx, events: list[Event]) -> None:
    if events:
        wiring.dispatch(ctx, events)


def _statuses(value: str | None) -> frozenset[str] | None:
    if value is None or value == "all":
        return None
    if value == "active":
        return jso_hunt.ACTIVE
    parts = {part.strip() for part in value.split(",") if part.strip()}
    unknown = parts - jso_hunt.STATUSES
    if unknown:
        raise InvalidInput(f"unknown status: {sorted(unknown)[0]}")
    return frozenset(parts)


def _require_application(ctx: Ctx, app_id: int) -> jso_hunt.Application:
    application = _find_application(ctx, app_id)
    if application is None:
        raise NotFound(f"application {app_id}")
    return application


def _find_application(ctx: Ctx, app_id: int) -> jso_hunt.Application | None:
    _, applications = _list_applications(ctx.conn, ids=[app_id], limit=1)
    return applications[0] if applications else None


_APPLICATION_ORDER = {
    "updated": "updated_at DESC, id DESC",
    "next_action": "next_action_at IS NULL, next_action_at ASC, id ASC",
}


def _list_applications(
    conn: sqlite3.Connection,
    *,
    ids: Collection[int] | None = None,
    statuses: Collection[str] | None = None,
    company: str | None = None,
    job_ids: Collection[str] | None = None,
    order: str = "updated_at DESC, id DESC",
    limit: int = 200,
    offset: int = 0,
) -> tuple[int, list[jso_hunt.Application]]:
    where: list[str] = []
    params: list[Any] = []
    if ids is not None:
        if not ids:
            return 0, []
        where.append(f"id IN ({_placeholders(len(ids))})")
        params.extend(ids)
    if statuses is not None:
        if not statuses:
            return 0, []
        where.append(f"status IN ({_placeholders(len(statuses))})")
        params.extend(statuses)
    if company is not None:
        where.append("company = ? COLLATE NOCASE")
        params.append(company)
    if job_ids is not None:
        if not job_ids:
            return 0, []
        where.append(f"job_id IN ({_placeholders(len(job_ids))})")
        params.extend(job_ids)
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    total_row = db.row(conn.execute(f"SELECT COUNT(*) AS n FROM applications{clause}", params))
    total = 0 if total_row is None else int(total_row["n"])
    found = db.rows(
        conn.execute(
            f"SELECT * FROM applications{clause} ORDER BY {order} LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
    )
    return total, [_application(item) for item in found]


def _application(found: dict) -> jso_hunt.Application:
    return jso_hunt.Application(
        id=int(found["id"]),
        job_id=str(found["job_id"]),
        title=str(found["title"]),
        company=found["company"],
        url=found["url"],
        status=found["status"],
        channel=str(found["channel"]),
        document_ids=tuple(found["document_ids"] or ()),
        applied_at=found["applied_at"],
        next_action=found["next_action"],
        next_action_at=found["next_action_at"],
        posting_closed_at=found["posting_closed_at"],
        notes=str(found["notes"]),
        created_at=str(found["created_at"]),
        updated_at=str(found["updated_at"]),
    )


def _latest_document_ids(conn: sqlite3.Connection, job_id: str) -> list[int]:
    _, found = jso_match.list_documents(conn, job_id=job_id, limit=100)
    ids: list[int] = []
    for kind in ("resume", "cover_letter"):
        document = _latest_kind(found, kind)
        if document is not None:
            ids.append(document.id)
    return ids


def _latest_kind(found: list[jso_match.Document], kind: str) -> jso_match.Document | None:
    for document in found:
        if document.kind == kind:
            return document
    return None


def _pdf_path(ctx: Ctx, document: jso_match.Document | None) -> Path | None:
    if document is None or not document.pdf_path:
        return None
    return ctx.cfg.docs_dir / document.pdf_path


def _fill_payload(result: Any) -> dict:
    if is_dataclass(result):
        return _plain(asdict(result))
    if hasattr(result, "to_dict"):
        return _plain(result.to_dict())
    if hasattr(result, "__dict__"):
        return _plain(dict(vars(result)))
    return _plain(dict(result))


def _job_for_job(ctx: Ctx, job_id: str) -> JobRecord:
    job = trawl.get_job(ctx.conn, job_id)
    if job is not None:
        return job
    _, applications = _list_applications(ctx.conn, job_ids=[job_id], limit=1)
    if applications:
        application = applications[0]
        log.warning("job %s is gone; using the application snapshot", job_id)
        return _snapshot(job_id, application.title, application.company, application.url)
    match = jso_match.get_match(ctx.conn, job_id)
    if match is not None:
        log.warning("job %s is gone; using the match snapshot", job_id)
        return _snapshot(job_id, match.title, match.company, None)
    raise NotFound(f"job {job_id}")


def _job_for_application(ctx: Ctx, application: jso_hunt.Application) -> JobRecord:
    job = trawl.get_job(ctx.conn, application.job_id)
    if job is not None:
        return job
    log.warning("job %s is gone; using the application snapshot", application.job_id)
    return _snapshot(
        application.job_id,
        application.title,
        application.company,
        application.url,
    )


def _snapshot(
    job_id: str,
    title: str,
    company: str | None,
    url: str | None,
) -> JobRecord:
    return JobRecord(
        job_id=job_id,
        title=title,
        company=company,
        url=url,
        description=None,
        location=None,
        remote_type="unknown",
        country=None,
        salary=Salary(),
        posted_at=None,
        source="snapshot",
        open=False,
    )


def _market_for_job(ctx: Ctx, job_id: str) -> jso_hunt.MarketStats | None:
    job = trawl.get_job(ctx.conn, job_id)
    if job is not None:
        return trawl.salary_stats(ctx.conn, job.title, job.country, job.salary.currency)
    match = jso_match.get_match(ctx.conn, job_id)
    if match is None:
        return None
    return trawl.salary_stats(ctx.conn, match.title, None, None)


def _market_for_app(ctx: Ctx, app_id: int) -> jso_hunt.MarketStats | None:
    application = _find_application(ctx, app_id)
    if application is None:
        return None
    return _market_for_job(ctx, application.job_id)


def _task_counts(conn: sqlite3.Connection) -> dict[str, int]:
    found = db.row(
        conn.execute(
            """
            SELECT
              (SELECT COUNT(*) FROM tasks WHERE status = 'queued') AS queued,
              (SELECT COUNT(*) FROM tasks WHERE status = 'running') AS running,
              (SELECT COUNT(*) FROM tasks WHERE status = 'failed' AND finished_at >= ?) AS failed
            """,
            (add_days(now(), -1),),
        )
    )
    return {
        "queued": 0 if found is None else int(found["queued"]),
        "running": 0 if found is None else int(found["running"]),
        "failed_24h": 0 if found is None else int(found["failed"]),
    }


def _status_counts(conn: sqlite3.Connection) -> dict[str, int]:
    counts = {status: 0 for status in sorted(jso_hunt.STATUSES)}
    for found in db.rows(conn.execute("SELECT status, COUNT(*) AS n FROM applications GROUP BY status")):
        counts[str(found["status"])] = int(found["n"])
    return counts


def _profile_payload(profile: Profile) -> dict:
    return {
        "about_md": profile.about_md,
        "resume_md": profile.resume_md,
        "filters": _plain(asdict(profile.filters)),
        "contact": _plain(asdict(profile.contact)),
        "hash": profile.hash,
    }


def _plain(value: Any) -> Any:
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    return value


def _as_bool(value: Any) -> bool | None:
    if value is None or isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"true", "1", "yes"}:
        return True
    if text in {"false", "0", "no"}:
        return False
    return None


def _placeholders(count: int) -> str:
    return ",".join("?" for _ in range(count))
