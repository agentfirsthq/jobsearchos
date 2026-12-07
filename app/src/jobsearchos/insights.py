"""Read-only analytics behind the dashboard charts and the matching MCP tools."""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any

import jso_hunt
from jso_core import db
from jso_core.clock import now, parse, today
from jso_core.errors import InvalidInput

from jobsearchos import services, timeline
from jobsearchos.adapters import trawl
from jobsearchos.bootstrap import Ctx

_BUCKET_WIDTH = 10
_BUCKET_COUNT = 10
_MAX_WEEKS = 52
_MAX_DAYS = 90
_PIPELINE_WEEKS = 8
_TOP_COUNTRIES = 8
_TOP_COMPANIES = 8
_TOP_SKILLS = 12
_MIN_SALARY_ROWS = 3
_RECENT_LIMIT = 30
_KNOWN_REMOTE = ("fully_remote", "hybrid", "onsite")

STAGE_ORDER = (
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
# A company answering an application: any state past "applied" except the ones the user or silence cause.
_REPLY_STATUSES = frozenset({"screening", "interview", "final", "offer", "accepted", "rejected"})
_APPLIED_STATUSES = frozenset(STAGE_ORDER) - {"draft", "withdrawn"}


def jobs_insight(ctx: Ctx) -> dict[str, Any]:
    buckets = [
        {
            "from": index * _BUCKET_WIDTH,
            "to": index * _BUCKET_WIDTH + _BUCKET_WIDTH - 1 if index < _BUCKET_COUNT - 1 else 100,
            "count": 0,
            "shortlist": 0,
            "reject": 0,
        }
        for index in range(_BUCKET_COUNT)
    ]
    verdicts = {"shortlist": 0, "later": 0, "reject": 0, "unrated": 0}
    total_open = 0
    scored = 0
    if trawl.tables_exist(ctx.conn):
        found = db.rows(
            ctx.conn.execute(
                """
                SELECT
                  CASE WHEN j.score IS NULL THEN NULL
                       ELSE MIN(MAX(j.score, 0) / ?, ?) END AS bucket,
                  m.verdict AS verdict,
                  COUNT(*) AS n
                FROM jobs j
                LEFT JOIN matches m ON m.job_id = j.dedup_hash
                WHERE j.closed_at IS NULL
                GROUP BY bucket, verdict
                """,
                (_BUCKET_WIDTH, _BUCKET_COUNT - 1),
            )
        )
        for item in found:
            count = int(item["n"])
            total_open += count
            verdict = item["verdict"] or "unrated"
            verdicts[verdict] += count
            if item["bucket"] is None:
                continue
            scored += count
            bucket = buckets[int(item["bucket"])]
            bucket["count"] += count
            if verdict in ("shortlist", "reject"):
                bucket[verdict] += count
    return {"total_open": total_open, "scored": scored, "buckets": buckets, "verdicts": verdicts}


def market(ctx: Ctx, weeks: int = 8) -> dict[str, Any]:
    weeks = _clamp(weeks, 1, _MAX_WEEKS, "weeks")
    week_starts = _week_starts(weeks)
    result: dict[str, Any] = {
        "weeks": [{"week": start, "new": 0, "closed": 0, "posted": 0} for start in week_starts],
        "total_open": 0,
        "countries": [],
        "companies": [],
        "remote_share": None,
        "remote_mix": {},
        "skills": [],
        "salary": [],
        "salary_missing": 0,
    }
    if not trawl.tables_exist(ctx.conn):
        return result

    by_week = {item["week"]: item for item in result["weeks"]}
    since = week_starts[0]
    _add_weekly(
        by_week,
        "new",
        ctx.conn.execute(
            """
            SELECT substr(COALESCE(j.scraped_at, r.started_at), 1, 10) AS day, COUNT(*) AS n
            FROM jobs j LEFT JOIN runs r ON r.id = j.first_run
            WHERE COALESCE(j.scraped_at, r.started_at) >= ?
            GROUP BY day
            """,
            (since,),
        ),
    )
    _add_weekly(
        by_week,
        "closed",
        ctx.conn.execute(
            """
            SELECT substr(closed_at, 1, 10) AS day, COUNT(*) AS n
            FROM jobs WHERE closed_at >= ? GROUP BY day
            """,
            (since,),
        ),
    )

    # `new` counts when this install first saw a job; `posted` is the board's own date, so it
    # shows market activity from the first trawl on.
    _add_weekly(
        by_week,
        "posted",
        ctx.conn.execute(
            "SELECT substr(posted_at, 1, 10) AS day, COUNT(*) AS n FROM jobs WHERE posted_at >= ? GROUP BY day",
            (since,),
        ),
    )

    result["countries"] = [
        {"value": str(item["country"]), "count": int(item["n"])}
        for item in db.rows(
            ctx.conn.execute(
                """
                SELECT country, COUNT(*) AS n FROM jobs
                WHERE closed_at IS NULL AND country IS NOT NULL AND country NOT IN ('', 'Unknown')
                GROUP BY country ORDER BY n DESC, country ASC LIMIT ?
                """,
                (_TOP_COUNTRIES,),
            )
        )
    ]

    remote = Counter(
        {
            str(item["remote_type"]): int(item["n"])
            for item in db.rows(
                ctx.conn.execute(
                    "SELECT remote_type, COUNT(*) AS n FROM jobs WHERE closed_at IS NULL GROUP BY remote_type"
                )
            )
        }
    )
    known = sum(remote[kind] for kind in _KNOWN_REMOTE)
    result["remote_share"] = round(remote["fully_remote"] / known, 4) if known else None
    total_open = sum(remote.values())
    result["total_open"] = total_open
    result["remote_mix"] = {kind: remote[kind] for kind in _KNOWN_REMOTE} | {"unknown": total_open - known}
    result["companies"] = [
        {"company": str(item["company"]), "count": int(item["n"])}
        for item in db.rows(
            ctx.conn.execute(
                """
                SELECT company, COUNT(*) AS n FROM jobs
                WHERE closed_at IS NULL AND company IS NOT NULL AND trim(company) != ''
                GROUP BY company ORDER BY n DESC, company ASC LIMIT ?
                """,
                (_TOP_COMPANIES,),
            )
        )
    ]

    result["skills"] = _skills(ctx, total_open)
    result["salary"], result["salary_missing"] = _salary(ctx, total_open)
    return result


def pipeline_insight(ctx: Ctx) -> dict[str, Any]:
    applications = db.rows(ctx.conn.execute("SELECT id, status, created_at, applied_at FROM applications"))
    changes: dict[int, list[dict]] = defaultdict(list)
    for item in db.rows(
        ctx.conn.execute(
            "SELECT application_id, at, data_json FROM events WHERE type = 'status_change' ORDER BY at ASC, id ASC"
        )
    ):
        changes[int(item["application_id"])].append(item)

    end = parse(now())
    spent: dict[str, list[float]] = defaultdict(list)
    counts: Counter[str] = Counter()
    applied = 0
    replied = 0
    for application in applications:
        status = str(application["status"])
        counts[status] += 1
        visited, durations = _status_history(application, changes.get(int(application["id"]), []), end)
        for name, days in durations.items():
            spent[name].append(days)
        if application["applied_at"] or visited & _APPLIED_STATUSES:
            applied += 1
            if visited & _REPLY_STATUSES:
                replied += 1

    stages = [
        {
            "status": name,
            "count": counts[name],
            "median_days": round(statistics.median(spent[name]), 1) if spent[name] else None,
        }
        for name in STAGE_ORDER
    ]

    week_starts = _week_starts(_PIPELINE_WEEKS)
    weekly = {start: 0 for start in week_starts}
    for item in db.rows(
        ctx.conn.execute(
            "SELECT substr(applied_at, 1, 10) AS day, COUNT(*) AS n FROM applications "
            "WHERE applied_at >= ? GROUP BY day",
            (week_starts[0],),
        )
    ):
        week = _week_of(str(item["day"]))
        if week in weekly:
            weekly[week] += int(item["n"])
    return {
        "stages": stages,
        "applied": applied,
        "replied": replied,
        "reply_rate": round(replied / applied, 4) if applied else None,
        "weekly": [{"week": start, "applied": weekly[start]} for start in week_starts],
    }


def agent_activity(ctx: Ctx, days: int = 14) -> dict[str, Any]:
    days = _clamp(days, 1, _MAX_DAYS, "days")
    day_list = [
        (date.fromisoformat(today()) - timedelta(days=offset)).isoformat() for offset in range(days - 1, -1, -1)
    ]
    per_day = {day: {"day": day, "done": 0, "failed": 0, "other": 0} for day in day_list}
    by_kind: dict[str, dict[str, Any]] = {}
    for item in db.rows(
        ctx.conn.execute(
            """
            SELECT substr(created_at, 1, 10) AS day, kind, status, COUNT(*) AS n
            FROM tasks WHERE created_at >= ? GROUP BY day, kind, status
            """,
            (day_list[0],),
        )
    ):
        count = int(item["n"])
        status = str(item["status"])
        per_day[str(item["day"])]["done" if status == "done" else "failed" if status == "failed" else "other"] += count
        entry = by_kind.setdefault(str(item["kind"]), {"kind": str(item["kind"]), "count": 0, "failed": 0})
        entry["count"] += count
        if status == "failed":
            entry["failed"] += count

    return {
        "days": list(per_day.values()),
        "by_kind": sorted(by_kind.values(), key=lambda entry: (-entry["count"], entry["kind"])),
        "recent": _recent(ctx),
        "queue": _queue(ctx),
    }


def _recent(ctx: Ctx) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for task in db.rows(
        ctx.conn.execute(
            """
            SELECT id, kind, subject, status, actor, COALESCE(finished_at, started_at, created_at) AS at
            FROM tasks ORDER BY at DESC, id DESC LIMIT ?
            """,
            (_RECENT_LIMIT,),
        )
    ):
        title = str(task["kind"]).replace("_", " ").capitalize()
        if task["subject"]:
            title = f"{title} · {task['subject']}"
        entries.append(
            {
                "at": task["at"],
                "actor": task["actor"],
                "kind": task["kind"],
                "title": title,
                "status": task["status"],
                "ref": _task_ref(int(task["id"]), task["subject"]),
            }
        )
    for event in db.rows(
        ctx.conn.execute(
            """
            SELECT e.at, e.actor, e.type, e.data_json, e.application_id, a.title AS application_title
            FROM events e JOIN applications a ON a.id = e.application_id
            ORDER BY e.at DESC, e.id DESC LIMIT ?
            """,
            (_RECENT_LIMIT,),
        )
    ):
        title = timeline._hunt_title(event["type"], event["data"] or {})
        entries.append(
            {
                "at": event["at"],
                "actor": event["actor"],
                "kind": event["type"],
                "title": f"{title} · {event['application_title']}",
                "status": None,
                "ref": {"kind": "application", "id": int(event["application_id"])},
            }
        )
    entries.sort(key=lambda entry: entry["at"], reverse=True)
    return entries[:_RECENT_LIMIT]


def _task_ref(task_id: int, subject: str | None) -> dict[str, Any]:
    kind, _, rest = (subject or "").partition(":")
    target = rest.split(":", 1)[0]
    if kind == "application" and target.isdigit():
        return {"kind": "application", "id": int(target)}
    if kind in ("job", "match") and target:
        return {"kind": "job", "id": target}
    return {"kind": "task", "id": task_id}


def _queue(ctx: Ctx) -> dict[str, int]:
    drafts = _scalar(ctx, "SELECT COUNT(*) FROM applications WHERE status = 'draft'")
    documents = _scalar(
        ctx,
        """
        SELECT COUNT(*) FROM documents d
        LEFT JOIN applications a ON a.job_id = d.job_id
        WHERE d.origin = 'generated'
          AND d.version = (SELECT MAX(version) FROM documents WHERE job_id = d.job_id AND kind = d.kind)
          AND (a.id IS NULL OR a.status = 'draft')
        """,
    )
    return {
        "drafts": drafts,
        "documents": documents,
        "followups_due": len(jso_hunt.due(ctx.conn)),
        "failed_tasks": services._task_counts(ctx.conn)["failed_24h"],
    }


def _skills(ctx: Ctx, total_open: int) -> list[dict[str, Any]]:
    # Engine skills, not board tags: tags mix stacks with categories like "sales".
    counter: Counter[str] = Counter()
    for item in ctx.conn.execute("SELECT skills FROM jobs WHERE closed_at IS NULL AND skills != ''"):
        counter.update(set(str(item["skills"]).split(",")))
    top = sorted(counter.items(), key=lambda pair: (-pair[1], pair[0]))[:_TOP_SKILLS]
    # The resume goes through the same vocabulary, so "golang" there counts as Go.
    resume = set(trawl.extract_skills(_resume_text(ctx)))
    return [
        {
            "skill": skill,
            "jobs": count,
            "share": round(count / total_open, 4) if total_open else 0.0,
            "in_resume": skill in resume,
        }
        for skill, count in top
    ]


def _resume_text(ctx: Ctx) -> str:
    try:
        return ctx.profile().resume_md.lower()
    except InvalidInput:
        return ""


def _salary(ctx: Ctx, total_open: int) -> tuple[list[dict[str, Any]], int]:
    by_currency: dict[str, list[float]] = defaultdict(list)
    usable = 0
    for item in ctx.conn.execute(
        """
        SELECT salary_min, salary_max, salary_currency FROM jobs
        WHERE closed_at IS NULL AND salary_currency IS NOT NULL AND salary_currency != ''
          AND (salary_min IS NOT NULL OR salary_max IS NOT NULL)
        """
    ):
        amounts = [value for value in (item["salary_min"], item["salary_max"]) if value]
        if not amounts:
            continue
        usable += 1
        by_currency[str(item["salary_currency"]).upper()].append(sum(amounts) / len(amounts))
    rows = [
        {
            "currency": currency,
            "count": len(values),
            "p25": round(_percentile(values, 0.25)),
            "p50": round(_percentile(values, 0.5)),
            "p75": round(_percentile(values, 0.75)),
        }
        for currency, values in by_currency.items()
        if len(values) >= _MIN_SALARY_ROWS
    ]
    rows.sort(key=lambda entry: (-entry["count"], entry["currency"]))
    return rows, total_open - usable


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _status_history(application: dict, changes: list[dict], end: Any) -> tuple[set[str], dict[str, float]]:
    """Statuses an application visited and the days it spent in each, ending at the current status."""
    current = str(application["status"])
    status = str(changes[0]["data"].get("from") or current) if changes else current
    cursor = parse(str(application["created_at"]))
    visited = {status}
    durations: dict[str, float] = defaultdict(float)
    for change in changes:
        moment = parse(str(change["at"]))
        durations[status] += max((moment - cursor).total_seconds(), 0.0) / 86400
        status = str(change["data"].get("to") or status)
        visited.add(status)
        cursor = moment
    durations[current] += max((end - cursor).total_seconds(), 0.0) / 86400
    visited.add(current)
    return visited, durations


def _add_weekly(by_week: dict[str, dict], key: str, cursor: Any) -> None:
    for item in cursor:
        week = _week_of(str(item["day"]))
        if week in by_week:
            by_week[week][key] += int(item["n"])


def _week_of(day: str) -> str:
    parsed = date.fromisoformat(day)
    return (parsed - timedelta(days=parsed.weekday())).isoformat()


def _week_starts(weeks: int) -> list[str]:
    current = date.fromisoformat(_week_of(today()))
    return [(current - timedelta(weeks=offset)).isoformat() for offset in range(weeks - 1, -1, -1)]


def _clamp(value: int, low: int, high: int, name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise InvalidInput(f"{name} must be an integer")
    return max(low, min(value, high))


def _scalar(ctx: Ctx, sql: str) -> int:
    found = ctx.conn.execute(sql).fetchone()
    return 0 if found is None else int(found[0])
