"""Command line interface: one subcommand group per process."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import threading
import webbrowser
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from jso_core.errors import InvalidInput, JsoError
from jso_core.llm import LLM, HttpLLM

from jobsearchos import logos, services, tasks
from jobsearchos.adapters import trawl
from jobsearchos.bootstrap import Ctx, init_project, open_ctx
from jobsearchos.config import load_config

log = logging.getLogger(__name__)

_llm_factory: Callable[[], LLM] = HttpLLM

_STATUSES = (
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
_CHANNELS = ("ats", "site", "email", "referral", "recruiter", "other")
_LOG_TYPES = ("note", "email", "call", "interview")
_TASK_STATUSES = ("queued", "running", "done", "failed")
_PREP_STAGES = ("screening", "interview", "final")
_VERDICTS = ("shortlist", "later", "reject")
_DRAIN_LIMIT = 1000
_MAX_CELL = 48


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)

    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 0

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)
    try:
        payload = handler(args)
    except JsoError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return _emit(payload, json_output=args.json)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jso", description="Job search OS command line.")
    parser.add_argument("--config", type=Path, default=None, help="path to config.yaml")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    sub = parser.add_subparsers(dest="command")

    init = sub.add_parser("init", help="copy example configs, migrate, print next steps")
    init.set_defaults(handler=_cmd_init)

    trawl_group = sub.add_parser("trawl", help="run and inspect trawls")
    trawl_sub = trawl_group.add_subparsers(dest="trawl_command", required=True)

    trawl_run = trawl_sub.add_parser("run", help="run a trawl in the foreground")
    trawl_run.set_defaults(handler=_cmd_trawl_run)

    trawl_search = trawl_sub.add_parser("search", help="search stored jobs")
    trawl_search.add_argument("--q", default="", help="full-text query")
    trawl_search.add_argument("--country", default="", help="country name or code")
    trawl_search.add_argument("--remote", default="", help="remote type")
    trawl_search.add_argument("--days", type=int, default=None, help="posted in the last N days")
    trawl_search.add_argument("--new-only", action="store_true", help="only the latest run")
    trawl_search.add_argument("--hide-ghost", action="store_true", help="hide ghost postings")
    trawl_search.add_argument("--limit", type=int, default=50)
    trawl_search.set_defaults(handler=_cmd_trawl_search)

    trawl_health = trawl_sub.add_parser("health", help="source health over recent runs")
    trawl_health.set_defaults(handler=_cmd_trawl_health)

    match_group = sub.add_parser("match", help="evaluate, shortlist and tailor")
    match_sub = match_group.add_subparsers(dest="match_command", required=True)

    match_run = match_sub.add_parser("run", help="evaluate jobs")
    match_run.add_argument("--limit", type=int, default=None)
    match_run.add_argument("--all", action="store_true", dest="all_jobs", help="all open unmatched jobs")
    match_run.set_defaults(handler=_cmd_match_run)

    match_show = match_sub.add_parser("show", help="show a job with its match")
    match_show.add_argument("job_id")
    match_show.set_defaults(handler=_cmd_match_show)

    match_list = match_sub.add_parser("list", help="list matches")
    match_list.add_argument("--verdict", choices=(*_VERDICTS, "all"), default="shortlist")
    match_list.add_argument("--min-score", type=int, default=None)
    match_list.add_argument("--stale", action="store_true")
    match_list.set_defaults(handler=_cmd_match_list)

    match_verdict = match_sub.add_parser("verdict", help="set a verdict")
    match_verdict.add_argument("job_ids", nargs="+", metavar="JOB_ID")
    match_verdict.add_argument("verdict", choices=_VERDICTS)
    match_verdict.add_argument("--note", default="")
    match_verdict.set_defaults(handler=_cmd_match_verdict)

    match_tailor = match_sub.add_parser("tailor", help="tailor a resume or cover letter")
    match_tailor.add_argument("job_id")
    match_tailor.add_argument("--kind", choices=("resume", "cover_letter"), default="resume")
    match_tailor.add_argument("--open", action="store_true", dest="open_pdf")
    match_tailor.set_defaults(handler=_cmd_match_tailor)

    company_group = sub.add_parser("company", help="company data")
    company_sub = company_group.add_subparsers(dest="company_command")
    company_logos = company_sub.add_parser("logos", help="fetch missing company logos")
    company_logos.add_argument("--limit", type=int, default=None)
    company_logos.set_defaults(handler=_cmd_company_logos)

    hunt_group = sub.add_parser("hunt", help="track applications")
    hunt_sub = hunt_group.add_subparsers(dest="hunt_command", required=True)

    hunt_add = hunt_sub.add_parser("add", help="start tracking a job")
    hunt_add.add_argument("job_id")
    hunt_add.add_argument("--status", choices=_STATUSES, default="applied")
    hunt_add.add_argument("--channel", choices=_CHANNELS, default=None)
    hunt_add.set_defaults(handler=_cmd_hunt_add)

    hunt_list = hunt_sub.add_parser("list", help="list applications")
    hunt_list.add_argument("--status", default="active", help="active, all or a status")
    hunt_list.set_defaults(handler=_cmd_hunt_list)

    hunt_show = hunt_sub.add_parser("show", help="show an application")
    hunt_show.add_argument("app_id", type=int, metavar="APP_ID")
    hunt_show.set_defaults(handler=_cmd_hunt_show)

    hunt_status = hunt_sub.add_parser("status", help="change an application status")
    hunt_status.add_argument("app_id", type=int, metavar="APP_ID")
    hunt_status.add_argument("status", choices=_STATUSES)
    hunt_status.add_argument("--note", default=None)
    hunt_status.add_argument("--next-at", default=None, dest="next_at")
    hunt_status.set_defaults(handler=_cmd_hunt_status)

    hunt_log = hunt_sub.add_parser("log", help="log a note, email, call or interview")
    hunt_log.add_argument("app_id", type=int, metavar="APP_ID")
    hunt_log.add_argument("type", choices=_LOG_TYPES)
    hunt_log.add_argument("text")
    hunt_log.set_defaults(handler=_cmd_hunt_log)

    hunt_today = hunt_sub.add_parser("today", help="what needs attention today")
    hunt_today.set_defaults(handler=_cmd_hunt_today)

    hunt_prep = hunt_sub.add_parser("prep", help="build an interview prep pack")
    hunt_prep.add_argument("app_id", type=int, metavar="APP_ID")
    hunt_prep.add_argument("--stage", choices=_PREP_STAGES, default=None)
    hunt_prep.set_defaults(handler=_cmd_hunt_prep)

    hunt_offer = hunt_sub.add_parser("offer", help="save offer terms")
    hunt_offer.add_argument("app_id", type=int, metavar="APP_ID")
    hunt_offer.add_argument("--base", type=int, default=None)
    hunt_offer.add_argument("--bonus", type=int, default=None)
    hunt_offer.add_argument("--equity", default=None)
    hunt_offer.add_argument("--currency", default=None)
    hunt_offer.add_argument("--deadline", default=None)
    hunt_offer.set_defaults(handler=_cmd_hunt_offer)

    hunt_compare = hunt_sub.add_parser("compare", help="compare offers")
    hunt_compare.add_argument("app_ids", nargs="*", type=int, metavar="APP_ID")
    hunt_compare.set_defaults(handler=_cmd_hunt_compare)

    hunt_counter = hunt_sub.add_parser("counter", help="draft a counter offer")
    hunt_counter.add_argument("app_id", type=int, metavar="APP_ID")
    hunt_counter.add_argument("--target", type=int, default=None)
    hunt_counter.set_defaults(handler=_cmd_hunt_counter)

    hunt_autofill = hunt_sub.add_parser("autofill", help="fill an application form")
    hunt_autofill.add_argument("app_id", type=int, metavar="APP_ID")
    hunt_autofill.set_defaults(handler=_cmd_hunt_autofill)

    hunt_contacts = hunt_sub.add_parser("contacts", help="list contacts")
    hunt_contacts.add_argument("--company", default=None)
    hunt_contacts.add_argument("--relation", default=None)
    hunt_contacts.set_defaults(handler=_cmd_hunt_contacts)

    hunt_contact_add = hunt_sub.add_parser("contact-add", help="add a contact")
    hunt_contact_add.add_argument("--name", required=True)
    hunt_contact_add.add_argument("--company", default=None)
    hunt_contact_add.add_argument("--role", default=None)
    hunt_contact_add.add_argument("--email", default=None)
    hunt_contact_add.add_argument("--link", default=None)
    hunt_contact_add.add_argument("--relation", default=None)
    hunt_contact_add.add_argument("--app", type=int, default=None, metavar="APP_ID")
    hunt_contact_add.set_defaults(handler=_cmd_hunt_contact_add)

    serve = sub.add_parser("serve", help="run the HTTP API and web UI")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)
    serve.add_argument("--no-scheduler", action="store_true", dest="no_scheduler")
    serve.add_argument("--no-worker", action="store_true", dest="no_worker")
    serve.set_defaults(handler=_cmd_serve)

    mcp = sub.add_parser("mcp", help="run the MCP server on stdio")
    mcp.set_defaults(handler=_cmd_mcp)

    schedule = sub.add_parser("schedule", help="run the scheduler and worker without HTTP")
    schedule.set_defaults(handler=_cmd_schedule)

    tasks_parser = sub.add_parser("tasks", help="list background tasks")
    tasks_parser.add_argument("--status", choices=_TASK_STATUSES, default=None)
    tasks_parser.set_defaults(handler=_cmd_tasks)

    return parser


# init


def _cmd_init(args: argparse.Namespace) -> dict:
    root = _root(args)
    created = init_project(root)
    with _context(args) as ctx:
        db_path = str(ctx.cfg.db_path)
    return {
        "root": str(root),
        "created": [str(path) for path in created],
        "db": db_path,
        "next_steps": ["jso trawl run", "jso match list", "jso hunt today", "jso serve"],
    }


# trawl


def _cmd_trawl_run(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        first = int(services.trawl_run(ctx)["task"]["id"])
        result: dict | None = None
        failure: str | None = None
        for _ in range(_DRAIN_LIMIT):
            task = tasks.run_next(ctx, min_id=first)
            if task is None:
                break
            if task.get("kind") != "trawl_run" or result is not None:
                continue
            if task.get("status") == "failed":
                failure = str(task.get("error") or "trawl failed")
            else:
                result = task.get("result")
        else:
            raise InvalidInput("task queue did not drain")
        if failure is not None:
            raise InvalidInput(failure)
        if result is None:
            raise InvalidInput("trawl did not run")
        return result


def _cmd_trawl_search(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        return services.jobs_list(
            ctx,
            q=args.q,
            country=args.country,
            remote=args.remote,
            days=args.days,
            new_only=args.new_only,
            hide_ghost=args.hide_ghost,
            limit=args.limit,
        )


def _cmd_trawl_health(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        return trawl.health(ctx.conn)


# company


def _cmd_company_logos(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        return logos.fetch_logos(ctx, limit=args.limit, progress=lambda line: print(line, file=sys.stderr, flush=True))


# match


def _cmd_match_run(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        if args.all_jobs:
            return _match_jobs(ctx, limit=args.limit)
        if args.limit is not None:
            return _match_jobs(ctx, limit=args.limit, new_only=True)
        run = _latest_run(ctx)
        if run is None:
            raise InvalidInput("no completed trawl run; run `jso trawl run` first")
        return services.evaluate_new(ctx, int(run["id"]))


def _match_jobs(ctx: Ctx, *, limit: int | None, new_only: bool = False) -> dict:
    evaluated = 0
    skipped = 0
    remaining = limit
    offset = 0
    page_size = 100
    while remaining is None or remaining > 0:
        page = services.jobs_list(
            ctx,
            limit=page_size,
            offset=offset,
            new_only=True if new_only else None,
        )
        items = page["items"]
        if not items:
            break
        offset += len(items)
        for item in items:
            if item.get("match") is not None:
                skipped += 1
                continue
            if remaining is not None and remaining <= 0:
                break
            services.evaluate(ctx, str(item["id"]))
            evaluated += 1
            if remaining is not None:
                remaining -= 1
        if len(items) < page_size:
            break
    return {"evaluated": evaluated, "skipped": skipped}


def _latest_run(ctx: Ctx) -> dict | None:
    stats = trawl.stats(ctx.conn)
    run = stats.get("last_run")
    return run if isinstance(run, dict) else None


def _cmd_match_show(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        return services.job_detail(ctx, args.job_id)


def _cmd_match_list(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        verdict = None if args.verdict == "all" else args.verdict
        return services.shortlist(
            ctx,
            verdict=verdict,
            min_score=args.min_score,
            stale=True if args.stale else None,
        )


def _cmd_match_verdict(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        return services.set_verdict(ctx, args.job_ids, args.verdict, note=args.note)


def _cmd_match_tailor(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        document = services.tailor(ctx, args.job_id, args.kind)
        if args.open_pdf:
            pdf = document.get("pdf_path")
            if not pdf:
                raise InvalidInput(f"document {document.get('id')} has no pdf")
            webbrowser.open(Path(str(pdf)).resolve().as_uri())
        return document


# hunt


def _cmd_hunt_add(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        return services.apply(
            ctx,
            args.job_id,
            status=args.status,
            channel=args.channel or "site",
        )


def _cmd_hunt_list(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        return services.applications(ctx, status=args.status)


def _cmd_hunt_show(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        return services.application_detail(ctx, args.app_id)


def _cmd_hunt_status(args: argparse.Namespace) -> dict:
    fields: dict[str, Any] = {}
    if args.note is not None:
        fields["note"] = args.note
    if args.next_at is not None:
        fields["next_action_at"] = args.next_at
    with _context(args) as ctx:
        return services.update_application(ctx, args.app_id, status=args.status, **fields)


def _cmd_hunt_log(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        return services.log_event(ctx, args.app_id, args.type, args.text)


def _cmd_hunt_today(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        return services.today(ctx)


def _cmd_hunt_prep(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        return services.prep(ctx, args.app_id, args.stage)


def _cmd_hunt_offer(args: argparse.Namespace) -> dict:
    fields = {
        name: getattr(args, name)
        for name in ("base", "bonus", "equity", "currency", "deadline")
        if getattr(args, name) is not None
    }
    with _context(args) as ctx:
        return services.save_offer(ctx, args.app_id, **fields)


def _cmd_hunt_compare(args: argparse.Namespace) -> list[dict]:
    with _context(args) as ctx:
        return services.compare_offers(ctx, args.app_ids or None)


def _cmd_hunt_counter(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        return services.counter(ctx, args.app_id, args.target)


def _cmd_hunt_autofill(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        return services.autofill(ctx, args.app_id)


def _cmd_hunt_contacts(args: argparse.Namespace) -> dict:
    filters = {name: getattr(args, name) for name in ("company", "relation") if getattr(args, name) is not None}
    with _context(args) as ctx:
        return services.contacts(ctx, **filters)


def _cmd_hunt_contact_add(args: argparse.Namespace) -> dict:
    fields = {
        name: getattr(args, name)
        for name in ("name", "company", "role", "email", "link", "relation")
        if getattr(args, name) is not None
    }
    with _context(args) as ctx:
        contact = services.add_contact(ctx, **fields)
        if args.app is not None:
            services.link_contact(ctx, args.app, int(contact["id"]))
        return contact


# processes


def _cmd_serve(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    from jobsearchos.server import serve

    serve(
        cfg,
        host=args.host or cfg.server.host,
        port=cfg.server.port if args.port is None else args.port,
        scheduler=not args.no_scheduler,
        worker=not args.no_worker,
    )


def _cmd_mcp(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    from jobsearchos.mcp_server import run

    run(cfg)


def _cmd_schedule(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    from jobsearchos import scheduler as scheduler_module

    stop = threading.Event()
    worker = threading.Thread(target=tasks.worker_loop, args=(cfg, stop), daemon=True, name="jso-worker")
    worker.start()
    try:
        scheduler_module.scheduler_loop(cfg, stop)
    finally:
        stop.set()
        worker.join(timeout=5)


def _cmd_tasks(args: argparse.Namespace) -> dict:
    with _context(args) as ctx:
        found = tasks.list_tasks(ctx, status=args.status)
    return {"total": len(found), "items": found}


# helpers


@contextmanager
def _context(args: argparse.Namespace) -> Iterator[Ctx]:
    cfg = load_config(args.config)
    ctx = open_ctx(cfg, actor="you")
    ctx._llm = _llm_factory()
    try:
        yield ctx
    finally:
        ctx.conn.close()


def _root(args: argparse.Namespace) -> Path:
    if args.config is not None:
        return Path(args.config).resolve().parent.parent
    return Path.cwd()


def _emit(payload: Any, *, json_output: bool) -> int:
    if payload is None:
        return 0
    if json_output:
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    else:
        _render(payload)
    return 0


def _render(payload: Any) -> None:
    if isinstance(payload, list):
        _table(payload)
        return
    if not isinstance(payload, dict):
        print(payload)
        return
    items = payload.get("items")
    if isinstance(items, list):
        _table(items)
        total = payload.get("total")
        if total is not None:
            print(f"{total} total")
        return
    if set(payload) == {"text"}:
        print(payload["text"])
        return
    _pairs(payload)


def _pairs(payload: dict[str, Any]) -> None:
    for key, value in payload.items():
        label = key.replace("_", " ")
        if isinstance(value, dict):
            print(f"{label}:")
            for sub_key, sub_value in value.items():
                print(f"  {sub_key.replace('_', ' ')}: {_cell(sub_value, limit=None)}")
        elif isinstance(value, list) and value and isinstance(value[0], dict):
            print(f"{label}:")
            _table(value)
        elif isinstance(value, list) and value:
            print(f"{label}:")
            for item in value:
                print(f"  - {_cell(item, limit=None)}")
        elif isinstance(value, list):
            print(f"{label}: none")
        else:
            print(f"{label}: {_cell(value, limit=None)}")


def _table(rows: list[dict[str, Any]]) -> None:
    if not rows:
        print("none")
        return
    columns = _columns(rows)
    grid = [[_cell(row.get(column)) for column in columns] for row in rows]
    widths = [max(len(column), *(len(line[index]) for line in grid)) for index, column in enumerate(columns)]
    print("  ".join(column.ljust(widths[index]) for index, column in enumerate(columns)).rstrip())
    print("  ".join("-" * width for width in widths))
    for line in grid:
        print("  ".join(cell.ljust(widths[index]) for index, cell in enumerate(line)).rstrip())


def _columns(rows: list[dict[str, Any]]) -> list[str]:
    sample = rows[0]
    if {"job_id", "verdict", "reasons"} <= set(sample):
        return ["job_id", "title", "company", "score", "verdict", "stage", "stale", "has_application", "has_resume"]
    if {"kind", "status", "subject"} <= set(sample):
        return ["id", "kind", "subject", "status", "actor", "created_at", "error"]
    if {"id", "title", "status", "channel"} <= set(sample):
        return ["id", "title", "company", "status", "channel", "next_action", "next_action_at", "updated_at"]
    if {"relation", "name"} <= set(sample):
        return ["id", "name", "company", "role", "email", "relation"]
    if {"source", "status", "last_count"} <= set(sample):
        return ["source", "status", "last_count", "typical_count", "last_error"]
    if {"is_new", "title", "company"} <= set(sample):
        return [
            "id",
            "title",
            "company",
            "location",
            "remote_type",
            "salary_min",
            "salary_max",
            "score",
            "is_new",
        ]
    return list(sample)


def _cell(value: Any, *, limit: int | None = _MAX_CELL) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, dict | list | tuple):
        text = json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)
    else:
        text = str(value)
    text = " ".join(text.split())
    if limit is None or len(text) <= limit:
        return text
    return f"{text[: limit - 3]}..."


if __name__ == "__main__":
    sys.exit(main())
