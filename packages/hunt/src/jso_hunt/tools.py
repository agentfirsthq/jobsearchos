"""MCP tools over the hunt pipeline, follow-ups, prep, offers and contacts."""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any, cast

from jso_core.errors import InvalidInput, NotFound
from jso_core.llm import LLM, for_agent
from jso_core.mcp import INT, STR, Tool, array, enum
from jso_core.profile import Profile
from jso_core.records import Event, JobRecord

from jso_hunt.contacts import add_contact, link_contact, list_contacts
from jso_hunt.followups import digest
from jso_hunt.offers import MarketStats, compare, draft_counter
from jso_hunt.pipeline import LogType, create_application, log, set_status, update_application
from jso_hunt.prep import PrepStage, build_prep, latest_prep
from jso_hunt.store import (
    ACTIVE,
    STATUSES,
    Application,
    Status,
    counts_by_status,
    get_application,
    list_applications,
    list_events,
)

_PREP_STAGES: tuple[str, ...] = ("screening", "interview", "final")
_PREP_STAGE_SET: frozenset[str] = frozenset(_PREP_STAGES)
_LOG_TYPES: tuple[str, ...] = ("note", "email", "call", "interview")
_CHANNELS: tuple[str, ...] = ("ats", "site", "email", "referral", "recruiter", "other")
_RELATIONS: tuple[str, ...] = ("recruiter", "referrer", "interviewer", "hiring_manager", "other")
_CONTACT_FIELDS: frozenset[str] = frozenset({"name", "company", "role", "email", "link", "relation", "notes"})


@dataclass(frozen=True, slots=True)
class HuntContext:
    conn: Callable[[], sqlite3.Connection]
    get_job: Callable[[str], JobRecord | None]
    get_profile: Callable[[], Profile]
    get_llm: Callable[[], LLM]
    market_for: Callable[[int], MarketStats | None]
    on_events: Callable[[list[Event]], None]


def _emit(ctx: HuntContext, events: list[Event]) -> None:
    if events:
        ctx.on_events(events)


def _require_app(conn: sqlite3.Connection, app_id: int) -> Application:
    app = get_application(conn, app_id)
    if app is None:
        raise NotFound(f"application {app_id}")
    return app


def _statuses(value: str) -> frozenset[Status] | None:
    if value == "all":
        return None
    if value == "active":
        return ACTIVE
    if value in STATUSES:
        return frozenset({cast(Status, value)})
    raise InvalidInput(f"unknown status filter: {value}")


def _hunt_apply(
    ctx: HuntContext,
    job_id: str,
    status: str = "draft",
    channel: str = "site",
    document_ids: list[int] | None = None,
    notes: str = "",
) -> dict[str, Any]:
    job = ctx.get_job(job_id)
    if job is None:
        raise NotFound(f"job {job_id}")
    app, events = create_application(
        ctx.conn(),
        job,
        actor="agent",
        status=cast(Status, status),
        channel=channel,
        document_ids=tuple(document_ids or ()),
        notes=notes,
    )
    _emit(ctx, events)
    return app.to_dict()


def _hunt_update(
    ctx: HuntContext,
    application_id: int,
    status: str | None = None,
    note: str | None = None,
    next_action: str | None = None,
    next_action_at: str | None = None,
    log_type: str | None = None,
    log_text: str | None = None,
    document_ids: list[int] | None = None,
) -> dict[str, Any]:
    conn = ctx.conn()
    app = _require_app(conn, application_id)
    if log_type is not None and not log_text:
        raise InvalidInput("log_text is required with log_type")
    events: list[Event] = []
    if status is not None:
        app, events = set_status(conn, application_id, cast(Status, status), actor="agent", note=note or "")
    if next_action is not None or next_action_at is not None or document_ids is not None:
        app = update_application(
            conn,
            application_id,
            actor="agent",
            next_action=next_action,
            next_action_at=next_action_at,
            document_ids=document_ids,
        )
    if log_type is not None:
        log(conn, application_id, cast(LogType, log_type), log_text, actor="agent")
        app = _require_app(conn, application_id)
    _emit(ctx, events)
    timeline = list_events(conn, application_id)[-5:]
    return {"application": app.to_dict(), "timeline": [entry.to_dict() for entry in timeline]}


def _hunt_pipeline(
    ctx: HuntContext,
    status: str = "active",
    company: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    conn = ctx.conn()
    _, found = list_applications(conn, statuses=_statuses(status), company=company, limit=limit)
    return {
        "counts": dict(counts_by_status(conn)),
        "items": [app.to_dict() for app in found],
    }


def _hunt_application(ctx: HuntContext, application_id: int) -> dict[str, Any]:
    conn = ctx.conn()
    app = _require_app(conn, application_id)
    prep: dict[str, str] = {}
    for stage in _PREP_STAGES:
        found = latest_prep(conn, application_id, cast(PrepStage, stage))
        if found is not None:
            prep[stage] = found.pack_md
    offers = compare(conn, [application_id])
    contacts = list_contacts(conn, application_id=application_id)[1]
    return {
        "application": app.to_dict(),
        "timeline": [entry.to_dict() for entry in list_events(conn, application_id)],
        "prep": prep,
        "offer": offers[0] if offers else None,
        "contacts": [contact.to_dict() for contact in contacts],
    }


def _hunt_due(ctx: HuntContext, on: str | None = None) -> dict[str, Any]:
    return digest(ctx.conn(), on=on)


def _hunt_prep(
    ctx: HuntContext, application_id: int, stage: str | None = None, reply: str | None = None
) -> dict[str, Any]:
    conn = ctx.conn()
    app = _require_app(conn, application_id)
    chosen = stage or (app.status if app.status in _PREP_STAGE_SET else "interview")
    job = ctx.get_job(app.job_id)
    if job is None:
        raise NotFound(f"job {app.job_id}")
    prep, events = build_prep(
        conn,
        application_id,
        job,
        ctx.get_profile(),
        for_agent(ctx.get_llm(), reply),
        cast(PrepStage, chosen),
        actor="agent",
    )
    _emit(ctx, events)
    return {"prep_id": prep.id, "stage": prep.stage, "pack_md": prep.pack_md}


def _hunt_offers(
    ctx: HuntContext,
    application_ids: list[int] | None = None,
    counter_for: int | None = None,
    target: int | None = None,
    reply: str | None = None,
) -> dict[str, Any]:
    conn = ctx.conn()
    ids = None if application_ids is None else list(application_ids)
    market_ids = ids if ids is not None else [item["application_id"] for item in compare(conn)]
    market: dict[int, MarketStats] = {}
    for app_id in market_ids:
        stats = ctx.market_for(app_id)
        if stats is not None:
            market[app_id] = stats
    comparison = compare(conn, ids, market)
    counter: str | None = None
    if counter_for is not None:
        counter = draft_counter(
            conn,
            counter_for,
            for_agent(ctx.get_llm(), reply),
            ctx.get_profile(),
            market=ctx.market_for(counter_for),
            target=target,
        )
    return {"comparison": comparison, "counter": counter}


def _hunt_contacts(
    ctx: HuntContext,
    company: str | None = None,
    relation: str | None = None,
    q: str = "",
    add: dict[str, Any] | None = None,
    link_to_application: int | None = None,
) -> dict[str, Any]:
    conn = ctx.conn()
    if add is not None:
        unknown = set(add) - _CONTACT_FIELDS
        if unknown:
            raise InvalidInput(f"unknown contact field: {sorted(unknown)[0]}")
        if not str(add.get("name") or "").strip():
            raise InvalidInput("contact name is required")
        if link_to_application is not None:
            _require_app(conn, link_to_application)
        contact = add_contact(
            conn,
            name=str(add["name"]),
            company=add.get("company"),
            role=add.get("role"),
            email=add.get("email"),
            link=add.get("link"),
            relation=str(add.get("relation") or "other"),
            notes=str(add.get("notes") or ""),
        )
        if link_to_application is not None:
            link_contact(conn, link_to_application, contact.id, actor="agent")
    _, found = list_contacts(
        conn,
        company=company,
        relation=relation,
        q=q,
        application_id=link_to_application,
    )
    return {"items": [contact.to_dict() for contact in found]}


def tools(ctx: HuntContext) -> list[Tool]:
    add_schema = {
        "type": "object",
        "properties": {
            "name": STR,
            "company": STR,
            "role": STR,
            "email": STR,
            "link": STR,
            "relation": enum(*_RELATIONS),
            "notes": STR,
        },
        "required": ["name"],
        "additionalProperties": False,
    }
    return [
        Tool(
            "hunt_apply",
            "Create a hunt application for a job.",
            {
                "job_id": STR,
                "status": enum("draft", "applied"),
                "channel": enum(*_CHANNELS),
                "document_ids": array(INT),
                "notes": STR,
            },
            partial(_hunt_apply, ctx),
            required=("job_id",),
        ),
        Tool(
            "hunt_update",
            "Change status, plan the next action, attach tailored documents (match document ids) "
            "or add a timeline entry. Leave status draft for applications the user still has to "
            "submit: they review drafts in the app and submit them themselves.",
            {
                "application_id": INT,
                "status": enum(*sorted(STATUSES)),
                "note": STR,
                "next_action": STR,
                "next_action_at": STR,
                "log_type": enum(*_LOG_TYPES),
                "log_text": STR,
                "document_ids": array(INT),
            },
            partial(_hunt_update, ctx),
            required=("application_id",),
        ),
        Tool(
            "hunt_pipeline",
            "List applications with status counts.",
            {
                "status": enum("active", "all", *sorted(STATUSES)),
                "company": STR,
                "limit": INT,
            },
            partial(_hunt_pipeline, ctx),
        ),
        Tool(
            "hunt_application",
            "Show one application with timeline, prep, offer and contacts.",
            {"application_id": INT},
            partial(_hunt_application, ctx),
            required=("application_id",),
        ),
        Tool(
            "hunt_due",
            "Follow-up digest for a date.",
            {"on": STR},
            partial(_hunt_due, ctx),
        ),
        Tool(
            "hunt_prep",
            "Build an interview prep pack for an application. Without a server LLM key it returns "
            "needs_reply: write the JSON pack yourself and call again with reply.",
            {"application_id": INT, "stage": enum(*_PREP_STAGES), "reply": STR},
            partial(_hunt_prep, ctx),
            required=("application_id",),
        ),
        Tool(
            "hunt_offers",
            "Compare offers and optionally draft a counter-offer. Without a server LLM key the "
            "counter draft returns needs_reply: write it yourself and call again with reply.",
            {"application_ids": array(INT), "counter_for": INT, "target": INT, "reply": STR},
            partial(_hunt_offers, ctx),
        ),
        Tool(
            "hunt_contacts",
            "List contacts or add one, optionally linking it to an application.",
            {
                "company": STR,
                "relation": enum(*_RELATIONS),
                "q": STR,
                "add": add_schema,
                "link_to_application": INT,
            },
            partial(_hunt_contacts, ctx),
        ),
    ]
