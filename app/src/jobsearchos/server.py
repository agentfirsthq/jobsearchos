"""HTTP API and the static web build."""

from __future__ import annotations

import importlib.util
import ipaddress
import json
import logging
import mimetypes
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import PackageNotFoundError, version
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import jso_match
from jso_core.errors import Conflict, InvalidInput, JsoError, NotFound
from jso_core.llm import llm_configured

from jobsearchos import insights, logos, search, services, settings, tasks, timeline, views
from jobsearchos.adapters import trawl
from jobsearchos.bootstrap import Ctx, open_ctx, web_dist
from jobsearchos.config import Config, LiveConfig
from jobsearchos.notify import telegram_configured

log = logging.getLogger(__name__)

MAX_BODY = 2 * 1024 * 1024
_JSON_TYPE = "application/json; charset=utf-8"
_local = threading.local()


class _BodyTooLarge(Exception):
    pass


@dataclass(frozen=True)
class _File:
    data: bytes
    content_type: str
    headers: dict[str, str] | None = None


RequestHandler = Callable[
    [Ctx, re.Match[str], dict[str, str], dict[str, Any]],
    tuple[int, Any],
]


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], cfg: Config) -> None:
        super().__init__(address, _Handler)
        self.live = LiveConfig(cfg)

    @property
    def cfg(self) -> Config:
        return self.live.get()


def _ctx(cfg: Config) -> Ctx:
    current: Ctx | None = getattr(_local, "ctx", None)
    if current is None or current.cfg is not cfg:
        if current is not None:
            current.conn.close()
        current = open_ctx(cfg, actor="you")
        _local.ctx = current
    return current


def _query_int(query: dict[str, str], key: str, default: int | None = None) -> int | None:
    value = query.get(key)
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise InvalidInput(f"{key} must be an integer") from exc


def _query_bool(query: dict[str, str], key: str, default: bool | None = None) -> bool | None:
    value = query.get(key)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true"}


def _query_str(query: dict[str, str], key: str) -> str | None:
    value = query.get(key)
    return None if value is None or value == "" else value


def _view_filters(ctx: Ctx, view_id: int | None) -> dict[str, Any]:
    if view_id is None:
        return {}
    found = views.get_view(ctx, view_id)
    if found is None:
        raise NotFound(f"view {view_id}")
    config = found.get("config") or {}
    return dict(config.get("filters") or {})


def _status_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return ",".join(str(item) for item in value) or None
    return str(value)


def _ids(value: Any) -> list[int]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = [part for part in value.split(",") if part.strip()]
        try:
            return [int(part) for part in parts]
        except ValueError as exc:
            raise InvalidInput("ids must be a comma-separated list of integers") from exc
    if isinstance(value, (list, tuple)):
        try:
            return [int(item) for item in value]
        except (TypeError, ValueError) as exc:
            raise InvalidInput("ids must be integers") from exc
    raise InvalidInput("ids must be a list of integers")


# jobs and match


def _jobs(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.jobs_list(
        ctx,
        view_id=_query_int(query, "view"),
        q=_query_str(query, "q"),
        country=_query_str(query, "country"),
        remote=_query_str(query, "remote"),
        source=_query_str(query, "source"),
        skill=_query_str(query, "skill"),
        days=_query_int(query, "days"),
        min_score=_query_int(query, "min_score"),
        hide_ghost=_query_bool(query, "hide_ghost"),
        new_only=_query_bool(query, "new_only"),
        include_closed=_query_bool(query, "include_closed"),
        sort=_query_str(query, "sort"),
        limit=_query_int(query, "limit"),
        offset=_query_int(query, "offset"),
    )


def _job(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.job_detail(ctx, match.group(1))


def _evaluate(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.evaluate(ctx, match.group(1), force=bool(body.get("force", False)))


def _verdict(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    job_ids = body.get("job_ids") or []
    if not isinstance(job_ids, list):
        raise InvalidInput("job_ids must be a list")
    return 200, services.set_verdict(
        ctx,
        [str(job_id) for job_id in job_ids],
        str(body.get("verdict") or ""),
        str(body.get("note") or ""),
    )


def _shortlist(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.shortlist(
        ctx,
        view_id=_query_int(query, "view"),
        verdict=_query_str(query, "verdict") or "shortlist",
        min_score=_query_int(query, "min_score"),
        stale=_query_bool(query, "stale"),
        has_application=_query_bool(query, "has_application"),
        has_resume=_query_bool(query, "has_resume"),
        limit=_query_int(query, "limit", 50),
        offset=_query_int(query, "offset", 0),
    )


def _reevaluate(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    verdicts = body.get("verdicts")
    if verdicts is None:
        return 200, services.reevaluate_stale(ctx)
    if not isinstance(verdicts, list):
        raise InvalidInput("verdicts must be a list")
    return 200, services.reevaluate_stale(ctx, verdicts=tuple(str(item) for item in verdicts))


def _tailor(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.tailor_async(ctx, match.group(1), str(body.get("kind") or "resume"))


# documents


def _documents(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.documents(
        ctx,
        job_id=_query_str(query, "job_id"),
        kind=_query_str(query, "kind"),
        limit=_query_int(query, "limit", 100),
        offset=_query_int(query, "offset", 0),
    )


def _document(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.document(ctx, int(match.group(1)))


def _save_document(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    source_md = body.get("source_md")
    if not isinstance(source_md, str):
        raise InvalidInput("source_md must be a string")
    return 200, services.save_document(ctx, int(match.group(1)), source_md)


def _document_pdf(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    found = services.document(ctx, int(match.group(1)))
    pdf_path = found.get("pdf_path")
    if not pdf_path:
        raise NotFound(f"pdf for document {found['id']}")
    root = ctx.cfg.docs_dir.resolve()
    path = (root / str(pdf_path)).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise NotFound(f"pdf for document {found['id']}")
    return 200, _File(path.read_bytes(), "application/pdf")


# hunt


def _applications(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    filters = _view_filters(ctx, _query_int(query, "view"))
    status = _query_str(query, "status") or _status_value(filters.get("status")) or "active"
    company = _query_str(query, "company") or filters.get("company")
    return 200, services.applications(
        ctx,
        status=status,
        company=None if company is None else str(company),
        sort=_query_str(query, "sort") or "updated",
        limit=_query_int(query, "limit", 200),
        offset=_query_int(query, "offset", 0),
    )


def _apply(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    job_id = body.get("job_id")
    if not job_id:
        raise InvalidInput("job_id is required")
    document_ids = body.get("document_ids")
    if document_ids is not None:
        document_ids = _ids(document_ids)
    return 200, services.apply(
        ctx,
        str(job_id),
        status=str(body.get("status") or "draft"),
        channel=str(body.get("channel") or "site"),
        document_ids=document_ids,
        notes=str(body.get("notes") or ""),
    )


def _application(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.application_detail(ctx, int(match.group(1)))


def _update_application(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.update_application(ctx, int(match.group(1)), **body)


def _delete_application(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    services.delete_application(ctx, int(match.group(1)))
    return 200, {"ok": True}


def _log_event(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    extra = {key: body[key] for key in ("stage", "with", "scheduled_at") if body.get(key) is not None}
    return 200, services.log_event(
        ctx,
        int(match.group(1)),
        str(body.get("type") or "note"),
        str(body.get("text") or ""),
        **extra,
    )


def _prep(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    stage = body.get("stage")
    return 200, services.prep_async(ctx, int(match.group(1)), None if stage is None else str(stage))


def _offer(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.save_offer(ctx, int(match.group(1)), **body)


def _counter(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    target = body.get("target")
    if target is not None:
        try:
            target = int(target)
        except (TypeError, ValueError) as exc:
            raise InvalidInput("target must be an integer") from exc
    return 200, services.counter(ctx, int(match.group(1)), target)


def _autofill(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    app_id = int(match.group(1))
    if not _loopback(_client_address()):
        return 403, {"error": "autofill is only available from localhost"}
    return 200, services.autofill(ctx, app_id)


def _link_contact(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    services.link_contact(ctx, int(match.group(1)), int(match.group(2)))
    return 200, {"ok": True}


def _compare(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    ids = _ids(query.get("ids"))
    return 200, services.compare_offers(ctx, ids or None)


def _contacts(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    filters = _view_filters(ctx, _query_int(query, "view"))
    values: dict[str, Any] = {
        "company": _query_str(query, "company") or filters.get("company"),
        "relation": _query_str(query, "relation") or filters.get("relation"),
        "q": _query_str(query, "q") or "",
        "application_id": _query_int(query, "application_id"),
        "limit": _query_int(query, "limit", 200),
        "offset": _query_int(query, "offset", 0),
    }
    return 200, services.contacts(ctx, **{key: value for key, value in values.items() if value is not None})


def _contact(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.contact(ctx, int(match.group(1)))


def _add_contact(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.add_contact(ctx, **body)


def _update_contact(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.update_contact(ctx, int(match.group(1)), **body)


def _delete_contact(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    services.delete_contact(ctx, int(match.group(1)))
    return 200, {"ok": True}


# os


def _companies(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    filters = _view_filters(ctx, _query_int(query, "view"))
    key = _query_str(query, "filter") or filters.get("filter")
    return 200, search.companies(
        ctx,
        filter=None if key is None else str(key),
        q=_query_str(query, "q") or "",
        limit=_query_int(query, "limit", 200),
        offset=_query_int(query, "offset", 0),
    )


def _logo(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    data = logos.logo(ctx, _query_str(query, "name") or "")
    if data is None:
        raise NotFound("no logo")
    return 200, _File(data, "image/webp", {"Cache-Control": "max-age=86400"})


def _today(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.today(ctx)


def _insights(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, {"jobs": insights.jobs_insight(ctx), "pipeline": insights.pipeline_insight(ctx)}


def _market(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, insights.market(ctx, _query_int(query, "weeks", 8))


def _agent(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, insights.agent_activity(ctx, _query_int(query, "days", 14))


def _timeline(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    app_id = _query_int(query, "application_id")
    if app_id is not None:
        return 200, timeline.for_application(ctx, app_id)
    job_id = _query_str(query, "job_id")
    if job_id is not None:
        return 200, timeline.for_job(ctx, job_id)
    return 200, []


def _search(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, search.search(ctx, _query_str(query, "q") or "")


def _views(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    object_name = _query_str(query, "object")
    if object_name is not None:
        return 200, views.list_views(ctx, object_name)
    items: list[dict] = []
    for name in views.BUILTIN:
        items.extend(views.list_views(ctx, name))
    return 200, items


def _create_view(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    object_name = body.get("object")
    name = body.get("name")
    config = body.get("config")
    if not object_name or not name or not isinstance(config, dict):
        raise InvalidInput("object, name and config are required")
    return 200, views.create_view(ctx, str(object_name), str(name), config)


def _update_view(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    position = body.get("position")
    return 200, views.update_view(
        ctx,
        int(match.group(1)),
        name=None if body.get("name") is None else str(body["name"]),
        config=body.get("config"),
        position=None if position is None else _query_int({"position": str(position)}, "position"),
    )


def _delete_view(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    views.delete_view(ctx, int(match.group(1)))
    return 200, {"ok": True}


def _task_list(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, tasks.list_tasks(
        ctx,
        status=_query_str(query, "status"),
        subject=_query_str(query, "subject"),
    )


def _task(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    found = tasks.get_task(ctx, int(match.group(1)))
    if found is None:
        raise NotFound(f"task {match.group(1)}")
    return 200, found


def _trawl_run(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.trawl_run(ctx)


def _sources(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, trawl.health(ctx.conn)


def _stats(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    payload = dict(trawl.stats(ctx.conn))
    payload["counts"] = services.today(ctx)["counts"]
    return 200, payload


def _profile(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.profile_get(ctx)


def _save_profile(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, services.profile_save(ctx, **body)


def _meta(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, {
        "version": _version(),
        "typst": jso_match.typst_available(),
        "autofill": importlib.util.find_spec("playwright") is not None,
        "llm_configured": llm_configured(),
        "telegram": telegram_configured(),
        "trawl_ready": trawl.tables_exist(ctx.conn),
    }


def _settings(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, settings.settings_get(ctx.cfg)


def _save_settings(ctx: Ctx, match: re.Match[str], query: dict[str, str], body: dict[str, Any]) -> tuple[int, Any]:
    return 200, settings.settings_save(ctx.cfg, body)


def _version() -> str:
    try:
        return version("jobsearchos")
    except PackageNotFoundError:
        return "0.1.0"


ROUTES: list[tuple[str, re.Pattern[str], RequestHandler]] = [
    ("GET", re.compile(r"/api/jobs"), _jobs),
    ("GET", re.compile(r"/api/jobs/([^/]+)"), _job),
    ("POST", re.compile(r"/api/jobs/([^/]+)/evaluate"), _evaluate),
    ("POST", re.compile(r"/api/jobs/([^/]+)/tailor"), _tailor),
    ("POST", re.compile(r"/api/verdict"), _verdict),
    ("GET", re.compile(r"/api/shortlist"), _shortlist),
    ("POST", re.compile(r"/api/shortlist/reevaluate"), _reevaluate),
    ("GET", re.compile(r"/api/documents"), _documents),
    ("GET", re.compile(r"/api/documents/(\d+)/pdf"), _document_pdf),
    ("GET", re.compile(r"/api/documents/(\d+)"), _document),
    ("PUT", re.compile(r"/api/documents/(\d+)"), _save_document),
    ("GET", re.compile(r"/api/applications"), _applications),
    ("POST", re.compile(r"/api/applications"), _apply),
    ("GET", re.compile(r"/api/applications/(\d+)"), _application),
    ("PATCH", re.compile(r"/api/applications/(\d+)"), _update_application),
    ("DELETE", re.compile(r"/api/applications/(\d+)"), _delete_application),
    ("POST", re.compile(r"/api/applications/(\d+)/log"), _log_event),
    ("POST", re.compile(r"/api/applications/(\d+)/prep"), _prep),
    ("PUT", re.compile(r"/api/applications/(\d+)/offer"), _offer),
    ("POST", re.compile(r"/api/applications/(\d+)/counter"), _counter),
    ("POST", re.compile(r"/api/applications/(\d+)/autofill"), _autofill),
    ("POST", re.compile(r"/api/applications/(\d+)/contacts/(\d+)"), _link_contact),
    ("GET", re.compile(r"/api/offers/compare"), _compare),
    ("GET", re.compile(r"/api/contacts"), _contacts),
    ("POST", re.compile(r"/api/contacts"), _add_contact),
    ("GET", re.compile(r"/api/contacts/(\d+)"), _contact),
    ("PATCH", re.compile(r"/api/contacts/(\d+)"), _update_contact),
    ("DELETE", re.compile(r"/api/contacts/(\d+)"), _delete_contact),
    ("GET", re.compile(r"/api/companies"), _companies),
    ("GET", re.compile(r"/api/logo"), _logo),
    ("GET", re.compile(r"/api/today"), _today),
    ("GET", re.compile(r"/api/insights"), _insights),
    ("GET", re.compile(r"/api/market"), _market),
    ("GET", re.compile(r"/api/agent"), _agent),
    ("GET", re.compile(r"/api/timeline"), _timeline),
    ("GET", re.compile(r"/api/search"), _search),
    ("GET", re.compile(r"/api/views"), _views),
    ("POST", re.compile(r"/api/views"), _create_view),
    ("PATCH", re.compile(r"/api/views/(\d+)"), _update_view),
    ("DELETE", re.compile(r"/api/views/(\d+)"), _delete_view),
    ("GET", re.compile(r"/api/tasks"), _task_list),
    ("GET", re.compile(r"/api/tasks/(\d+)"), _task),
    ("POST", re.compile(r"/api/trawl/run"), _trawl_run),
    ("GET", re.compile(r"/api/sources"), _sources),
    ("GET", re.compile(r"/api/stats"), _stats),
    ("GET", re.compile(r"/api/profile"), _profile),
    ("PUT", re.compile(r"/api/profile"), _save_profile),
    ("GET", re.compile(r"/api/meta"), _meta),
    ("GET", re.compile(r"/api/settings"), _settings),
    ("PUT", re.compile(r"/api/settings"), _save_settings),
]


def _client_address() -> str:
    return str(getattr(_local, "client_address", ""))


def _loopback(value: str) -> bool:
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PUT(self) -> None:
        self._handle("PUT")

    def do_PATCH(self) -> None:
        self._handle("PATCH")

    def do_DELETE(self) -> None:
        self._handle("DELETE")

    def log_message(self, format: str, *args: Any) -> None:
        log.debug("%s %s", self.client_address[0], format % args)

    def finish(self) -> None:
        try:
            super().finish()
        finally:
            current: Ctx | None = getattr(_local, "ctx", None)
            if current is not None:
                current.conn.close()
                _local.ctx = None

    def _handle(self, method: str) -> None:
        _local.client_address = self.client_address[0]
        try:
            parts = urlsplit(self.path)
            path = unquote(parts.path)
            if path.startswith("/api/"):
                self._api(method, path, parts.query)
            else:
                self._static(path)
        except _BodyTooLarge:
            self._error(413, "request body is larger than 2 MB")
        except NotFound as exc:
            self._error(404, str(exc))
        except Conflict as exc:
            self._error(409, str(exc))
        except InvalidInput as exc:
            self._error(400, str(exc))
        except JsoError as exc:
            self._error(400, str(exc))
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            log.exception("request failed: %s %s", method, self.path)
            self._error(500, "internal server error")

    def _api(self, method: str, path: str, raw_query: str) -> None:
        query = {key: values[-1] for key, values in parse_qs(raw_query, keep_blank_values=True).items()}
        for route_method, pattern, handler in ROUTES:
            if route_method != method:
                continue
            found = pattern.fullmatch(path)
            if found is None:
                continue
            body = self._body() if method in {"POST", "PUT", "PATCH"} else {}
            ctx = _ctx(self.server.cfg)
            status, payload = handler(ctx, found, query, body)
            if isinstance(payload, _File):
                self._send(status, payload.data, payload.content_type, payload.headers)
            else:
                self._json(status, payload)
            return
        raise NotFound(f"no route for {method} {path}")

    def _body(self) -> dict[str, Any]:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            return {}
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise InvalidInput("invalid Content-Length") from exc
        if length > MAX_BODY:
            raise _BodyTooLarge
        if length <= 0:
            return {}
        data = self.rfile.read(length)
        if not data.strip():
            return {}
        try:
            parsed = json.loads(data)
        except json.JSONDecodeError as exc:
            raise InvalidInput(f"invalid JSON body: {exc}") from exc
        if not isinstance(parsed, dict):
            raise InvalidInput("JSON body must be an object")
        return parsed

    def _static(self, path: str) -> None:
        root = web_dist(self.server.cfg.root).resolve()
        index = root / "index.html"
        relative = path.lstrip("/")
        candidate = (root / relative).resolve() if relative else root
        if candidate.is_file() and candidate.is_relative_to(root):
            content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
            cache = "public, max-age=31536000, immutable" if path.startswith("/assets/") else "no-cache"
            self._send(200, candidate.read_bytes(), content_type, {"Cache-Control": cache})
            return
        if not index.is_file():
            self._error(404, "web build not found")
            return
        self._send(
            200,
            index.read_bytes(),
            "text/html; charset=utf-8",
            {"Cache-Control": "no-cache"},
        )

    def _json(self, status: int, payload: Any) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, data, _JSON_TYPE)

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"error": message})

    def _send(
        self,
        status: int,
        data: bytes,
        content_type: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if data:
            self.wfile.write(data)


def create_server(cfg: Config, host: str | None = None, port: int | None = None) -> ThreadingHTTPServer:
    address = (host or cfg.server.host, cfg.server.port if port is None else port)
    return _Server(address, cfg)


def serve(
    cfg: Config,
    *,
    host: str | None = None,
    port: int | None = None,
    worker: bool = True,
    scheduler: bool = True,
) -> None:
    stop = threading.Event()
    threads: list[threading.Thread] = []
    if worker:
        from jobsearchos.tasks import worker_loop

        thread = threading.Thread(target=worker_loop, args=(cfg, stop), name="jso-worker", daemon=True)
        thread.start()
        threads.append(thread)
    if scheduler:
        from jobsearchos.scheduler import scheduler_loop

        thread = threading.Thread(
            target=scheduler_loop,
            args=(cfg, stop),
            name="jso-scheduler",
            daemon=True,
        )
        thread.start()
        threads.append(thread)

    server = create_server(cfg, host, port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        for thread in threads:
            thread.join(timeout=5)
