"""MCP tools for evaluating jobs, triaging matches and tailoring documents."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from jso_core.errors import InvalidInput, NotFound
from jso_core.llm import LLM, for_agent
from jso_core.mcp import BOOL, INT, STR, Tool, enum
from jso_core.profile import Profile
from jso_core.records import Event, JobRecord

from jso_match import store
from jso_match.evaluate import evaluate, set_verdict
from jso_match.tailor import Kind, tailor

AGENT = "agent"
PREVIEW_CHARS = 600
MAX_LIMIT = 100


@dataclass(frozen=True, slots=True)
class MatchContext:
    conn: Callable[[], sqlite3.Connection]
    get_job: Callable[[str], JobRecord | None]
    get_profile: Callable[[], Profile]
    get_llm: Callable[[], LLM]
    docs_dir: Path
    on_events: Callable[[list[Event]], None]


def _required_job(ctx: MatchContext, job_id: str) -> JobRecord:
    job = ctx.get_job(job_id)
    if job is None:
        raise NotFound(f"no job {job_id}")
    return job


def _public_document(document: store.Document) -> dict[str, Any]:
    data = document.to_dict()
    data.pop("source_md")
    return data


def tools(ctx: MatchContext) -> list[Tool]:
    def match_evaluate(job_id: str, force: bool = False, reply: str | None = None) -> dict[str, Any]:
        job = _required_job(ctx, job_id)
        conn = ctx.conn()
        try:
            match, events = evaluate(
                conn,
                job,
                ctx.get_profile(),
                for_agent(ctx.get_llm(), reply),
                actor=AGENT,
                force=force or reply is not None,
            )
        finally:
            conn.close()
        if events:
            ctx.on_events(events)
        return match.to_dict()

    def match_shortlist(
        verdict: str = "shortlist",
        min_score: int | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        if not 0 <= limit <= MAX_LIMIT:
            raise InvalidInput(f"limit must be between 0 and {MAX_LIMIT}")
        if offset < 0:
            raise InvalidInput("offset must not be negative")
        conn = ctx.conn()
        try:
            total, matches = store.list_matches(
                conn,
                verdict=cast(store.Verdict, verdict),
                min_score=min_score,
                limit=limit,
                offset=offset,
            )
        finally:
            conn.close()
        return {"total": total, "items": [match.to_dict() for match in matches]}

    def match_set_verdict(job_id: str, verdict: str, note: str = "") -> dict[str, Any]:
        job = _required_job(ctx, job_id)
        conn = ctx.conn()
        try:
            match, events = set_verdict(
                conn,
                job.job_id,
                cast(store.Verdict, verdict),
                actor=AGENT,
                note=note,
                title=job.title,
                company=job.company,
                profile_hash=ctx.get_profile().hash,
            )
        finally:
            conn.close()
        if events:
            ctx.on_events(events)
        return match.to_dict()

    def match_tailor(job_id: str, kind: str, reply: str | None = None) -> dict[str, Any]:
        job = _required_job(ctx, job_id)
        conn = ctx.conn()
        try:
            document, events = tailor(
                conn,
                job,
                ctx.get_profile(),
                for_agent(ctx.get_llm(), reply),
                cast(Kind, kind),
                docs_dir=ctx.docs_dir,
                actor=AGENT,
            )
        finally:
            conn.close()
        if events:
            ctx.on_events(events)
        data = _public_document(document)
        data["preview"] = document.source_md[:PREVIEW_CHARS]
        return data

    def match_documents(job_id: str | None = None, kind: str | None = None) -> dict[str, Any]:
        if job_id is not None:
            _required_job(ctx, job_id)
        conn = ctx.conn()
        try:
            total, documents = store.list_documents(conn, job_id=job_id, kind=kind)
        finally:
            conn.close()
        return {"total": total, "items": [_public_document(document) for document in documents]}

    return [
        Tool(
            name="match_evaluate",
            description=(
                "Score one job against the saved profile and store the match. Call it for a job "
                "that has no fresh match yet; an unchanged match is returned as is unless force is "
                "true. Without a server LLM key it returns needs_reply with instructions and input: "
                "write the JSON reply yourself and call again with reply."
            ),
            props={"job_id": STR, "force": BOOL, "reply": STR},
            fn=match_evaluate,
            required=("job_id",),
        ),
        Tool(
            name="match_shortlist",
            description=(
                "List stored matches filtered by verdict, sorted by score. Call it to review the "
                "shortlist or other verdict buckets. Reads the database only and makes no LLM calls."
            ),
            props={
                "verdict": enum("shortlist", "later", "reject"),
                "min_score": INT,
                "limit": INT,
                "offset": INT,
            },
            fn=match_shortlist,
        ),
        Tool(
            name="match_set_verdict",
            description=(
                "Set a job verdict manually and mark the match as decided by a human. Call it when "
                "the user overrides an automatic verdict. Reads and writes the database, no LLM calls."
            ),
            props={"job_id": STR, "verdict": enum("shortlist", "later", "reject"), "note": STR},
            fn=match_set_verdict,
            required=("job_id", "verdict"),
        ),
        Tool(
            name="match_tailor",
            description=(
                "Generate a resume or cover letter tailored to one job and save a new document "
                "version. Call it only when the user wants application material for that job. "
                "Without a server LLM key it returns needs_reply: write the markdown yourself and "
                "call again with reply. The fact check rejects invented numbers, employers or dates."
            ),
            props={"job_id": STR, "kind": enum("resume", "cover_letter"), "reply": STR},
            fn=match_tailor,
            required=("job_id", "kind"),
        ),
        Tool(
            name="match_documents",
            description=(
                "List the latest saved resume and cover letter documents, optionally for one job or "
                "kind. Call it to find existing material before generating more. Reads the database "
                "only, no LLM calls, and omits the full markdown source."
            ),
            props={"job_id": STR, "kind": enum("resume", "cover_letter")},
            fn=match_documents,
        ),
    ]
