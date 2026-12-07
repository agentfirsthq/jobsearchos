"""MCP server exposing the OS layer over stdio."""

from __future__ import annotations

import sqlite3
from importlib.metadata import version
from typing import Any

import jso_hunt
from jso_core import db
from jso_core.errors import InvalidInput, NotFound
from jso_core.mcp import BOOL, INT, STR, Tool, enum, serve_stdio
from jso_core.records import Event, JobRecord
from jso_match.tools import MatchContext
from jso_match.tools import tools as match_tools

from jobsearchos import insights, search, services, tasks, timeline, wiring
from jobsearchos.adapters import trawl
from jobsearchos.bootstrap import Ctx, open_ctx
from jobsearchos.config import Config

_SERVER_NAME = "jobsearchos"
_SERVER_VERSION = version("jobsearchos")
_SEARCH_DOC = """Search open job postings.

q: words matched as whole words (4+ letters also as prefixes) in title, company, tags and description (all must match).
country: name or code, e.g. "Germany" or "DE". remote: fully_remote | hybrid | onsite.
source: collector name, e.g. "remoteok" or "ats" (matches "ats:greenhouse" too).
skill: one detected skill, e.g. "Python", "Kubernetes" or "C++" (see os_market skills).
days: posted within N days. hide_ghost: drop reposted and long-open postings.
new_only: only jobs first seen in the latest run.
sort: relevance (default; title hits first, newest when q is empty) | new | score. limit: at most 100."""


def build_tools(cfg: Config) -> dict[str, Tool]:
    ctx = open_ctx(cfg, actor="agent")

    def conn() -> sqlite3.Connection:
        return db.connect(str(cfg.db_path))

    def get_job(job_id: str) -> JobRecord | None:
        connection = conn()
        try:
            return trawl.get_job(connection, job_id)
        finally:
            connection.close()

    def market_for(app_id: int) -> jso_hunt.MarketStats | None:
        connection = conn()
        try:
            found = db.row(connection.execute("SELECT job_id FROM applications WHERE id = ?", (app_id,)))
            if found is None:
                return None
            job = trawl.get_job(connection, str(found["job_id"]))
            if job is None:
                return None
            return trawl.salary_stats(connection, job.title, job.country, job.salary.currency)
        finally:
            connection.close()

    def on_events(events: list[Event]) -> None:
        wiring.dispatch(ctx, events)

    match_ctx = MatchContext(
        conn=conn,
        get_job=get_job,
        get_profile=ctx.profile,
        get_llm=ctx.llm,
        docs_dir=cfg.docs_dir,
        on_events=on_events,
    )
    hunt_ctx = jso_hunt.HuntContext(
        conn=conn,
        get_job=get_job,
        get_profile=ctx.profile,
        get_llm=ctx.llm,
        market_for=market_for,
        on_events=on_events,
    )

    groups = [
        _trawl_tools(ctx),
        match_tools(match_ctx),
        jso_hunt.tools(hunt_ctx),
        _os_tools(ctx),
    ]
    return _merge(groups)


def run(cfg: Config) -> None:
    serve_stdio(
        build_tools(cfg),
        server_name=_SERVER_NAME,
        server_version=_SERVER_VERSION,
    )


def _merge(groups: list[list[Tool]]) -> dict[str, Tool]:
    tools: dict[str, Tool] = {}
    for group in groups:
        for tool in group:
            if tool.name in tools:
                raise ValueError(f"duplicate tool: {tool.name}")
            tools[tool.name] = tool
    return tools


def _trawl_tools(ctx: Ctx) -> list[Tool]:
    def trawl_search(
        q: str = "",
        country: str = "",
        remote: str = "",
        source: str = "",
        skill: str = "",
        days: int = 0,
        hide_ghost: bool = False,
        new_only: bool = False,
        sort: str = "",
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        return services.jobs_list(
            ctx,
            q=q,
            country=country,
            remote=remote,
            source=source,
            skill=skill,
            days=days,
            hide_ghost=hide_ghost,
            new_only=new_only,
            sort=sort,
            limit=min(limit, 100),
            offset=offset,
        )

    def trawl_get(job_id: str) -> dict[str, Any]:
        return services.job_detail(ctx, job_id)

    def trawl_new(run_id: int | None = None) -> dict[str, Any]:
        return trawl.diff(ctx.conn, run_id)

    def trawl_health(runs: int = 10) -> dict[str, Any]:
        return trawl.health(ctx.conn, runs)

    def trawl_run() -> dict[str, Any]:
        return services.trawl_run(ctx)

    return [
        Tool(
            name="trawl_search",
            description=_SEARCH_DOC,
            props={
                "q": STR,
                "country": STR,
                "remote": STR,
                "source": STR,
                "skill": STR,
                "days": INT,
                "hide_ghost": BOOL,
                "new_only": BOOL,
                "sort": enum("relevance", "new", "score"),
                "limit": INT,
                "offset": INT,
            },
            fn=trawl_search,
        ),
        Tool(
            name="trawl_get",
            description="Full posting with description, by the id returned from trawl_search.",
            props={"job_id": STR},
            fn=trawl_get,
            required=("job_id",),
        ),
        Tool(
            name="trawl_new",
            description=("Jobs first stored by a run and jobs that disappeared in it (latest run by default)."),
            props={"run_id": INT},
            fn=trawl_new,
        ),
        Tool(
            name="trawl_health",
            description="Per-source status (ok / degraded / empty / failing) over recent runs.",
            props={"runs": INT},
            fn=trawl_health,
        ),
        Tool(
            name="trawl_run",
            description=(
                "Enqueue a trawl run and return the task. MCP starts no worker; the task is picked "
                "up by `jso serve` or `jso schedule` when one is running."
            ),
            props={},
            fn=trawl_run,
        ),
    ]


def _os_tools(ctx: Ctx) -> list[Tool]:
    def os_today() -> dict[str, Any]:
        return services.today(ctx)

    def os_search(q: str) -> dict[str, Any]:
        return search.search(ctx, q)

    def os_timeline(
        job_id: str | None = None,
        application_id: int | None = None,
    ) -> dict[str, Any]:
        if application_id is not None:
            return {"items": timeline.for_application(ctx, application_id)}
        if job_id is not None:
            return {"items": timeline.for_job(ctx, job_id)}
        raise InvalidInput("job_id or application_id is required")

    def os_task(task_id: int) -> dict[str, Any]:
        task = tasks.get_task(ctx, task_id)
        if task is None:
            raise NotFound(f"task {task_id}")
        return task

    def os_profile(include_resume: bool = False) -> dict[str, Any]:
        profile = services.profile_get(ctx)
        if not include_resume:
            profile.pop("resume_md", None)
        return profile

    def os_market(weeks: int = 8) -> dict[str, Any]:
        return insights.market(ctx, weeks)

    def os_insights() -> dict[str, Any]:
        return {"jobs": insights.jobs_insight(ctx), "pipeline": insights.pipeline_insight(ctx)}

    def os_agent_activity(days: int = 14) -> dict[str, Any]:
        return insights.agent_activity(ctx, days)

    def os_company_queue(limit: int = 20) -> dict[str, Any]:
        return search.company_queue(ctx, limit=max(0, min(limit, 100)))

    def os_company_get(name: str) -> dict[str, Any]:
        return {"name": name, "info": search.company_info(ctx, name)}

    def os_company_save(name: str, sources: dict[str, str], **facts: str) -> dict[str, Any]:
        return search.save_company(ctx, name, facts, sources)

    return [
        Tool(
            name="os_company_queue",
            description=(
                "Companies with no researched facts yet, in the order to research them: applied or "
                "shortlisted first, then by open jobs."
            ),
            props={"limit": INT},
            fn=os_company_queue,
        ),
        Tool(
            name="os_company_get",
            description="Researched facts and their source URLs for one company; info is null when none are saved.",
            props={"name": STR},
            fn=os_company_get,
            required=("name",),
        ),
        Tool(
            name="os_company_save",
            description=(
                "Save researched facts about a company, replacing earlier ones. size: headcount, e.g. "
                "'200-500'. funding: stage and amount, e.g. 'Series C, $120M'. hq: city, country. summary: "
                "one or two sentences. sources maps every field you send to the URL of the page that "
                "states it; leave out what you could not verify."
            ),
            props={
                "name": STR,
                **{field: STR for field in search.COMPANY_FIELDS},
                "sources": {"type": "object", "additionalProperties": STR},
            },
            fn=os_company_save,
            required=("name", "sources"),
        ),
        Tool(
            name="os_today",
            description=(
                "Today's drafts waiting for the user to submit, due follow-ups, interviews, "
                "new shortlists, closed postings and task counts."
            ),
            props={},
            fn=os_today,
        ),
        Tool(
            name="os_search",
            description="Command-menu search across jobs, applications, contacts, companies and documents.",
            props={"q": STR},
            fn=os_search,
            required=("q",),
        ),
        Tool(
            name="os_timeline",
            description="Merged timeline for one job or one application.",
            props={"job_id": STR, "application_id": INT},
            fn=os_timeline,
        ),
        Tool(
            name="os_task",
            description="Show one background task by id.",
            props={"task_id": INT},
            fn=os_task,
            required=("task_id",),
        ),
        Tool(
            name="os_profile",
            description="Return the saved profile without resume_md unless include_resume is true.",
            props={"include_resume": BOOL},
            fn=os_profile,
        ),
        Tool(
            name="os_market",
            description=(
                "Market view: new postings per week, top countries, in-demand skills vs the resume, "
                "salary percentiles. weeks: 1-52 (default 8)."
            ),
            props={"weeks": INT},
            fn=os_market,
        ),
        Tool(
            name="os_insights",
            description="Jobs score distribution with verdicts, and pipeline conversion (stage times, reply rate).",
            props={},
            fn=os_insights,
        ),
        Tool(
            name="os_agent_activity",
            description=(
                "Recent agent work (tasks and events per day, by kind, latest 30 items) "
                "and the approval queue (drafts, generated documents, follow-ups due, failed tasks). "
                "days: 1-90 (default 14)."
            ),
            props={"days": INT},
            fn=os_agent_activity,
        ),
    ]
