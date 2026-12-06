"""Adapter around jobtrawl: the only app module that imports it."""

from __future__ import annotations

import logging
import re
import statistics
import subprocess
import sys
from collections import Counter
from collections.abc import Sequence

from jobtrawl import query
from jobtrawl.detect.skills import extract_skills as extract_skills
from jso_core.clock import add_days, now, parse
from jso_core.records import Event, JobRecord, Salary
from jso_hunt import MarketStats

from jobsearchos.config import Config

log = logging.getLogger(__name__)

_TIMEOUT = 2 * 60 * 60
_LOG_LINES = 20
_WORD_RE = re.compile(r"[a-z0-9+#]+")
_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "is",
        "job",
        "jobs",
        "of",
        "on",
        "or",
        "our",
        "position",
        "role",
        "the",
        "this",
        "to",
        "we",
        "with",
        "you",
        "your",
    }
)


def run_trawl(cfg: Config) -> dict:
    db = str(cfg.db_path)
    commands = [
        [sys.executable, "-m", "jobtrawl.cli", "--db", db, "collect", "--config", cfg.trawl.config],
    ]
    if cfg.trawl.heuristic_score:
        commands.append([sys.executable, "-m", "jobtrawl.cli", "--db", db, "score", "--mode", "heuristic"])

    error: str | None = None
    for command in commands:
        label = " ".join(command)
        try:
            completed = subprocess.run(command, capture_output=True, text=True, timeout=_TIMEOUT)
        except subprocess.TimeoutExpired as exc:
            output = _as_text(exc.stdout) + _as_text(exc.stderr)
            _log_tail(label, output)
            error = f"timed out after {_TIMEOUT}s: {label}"
            break
        except OSError as exc:
            log.error("could not run %s: %s", label, exc)
            error = f"{label}: {exc}"
            break

        if completed.returncode != 0:
            _log_tail(label, (completed.stdout or "") + (completed.stderr or ""))
            error = f"{label} exited with {completed.returncode}"
            break

    result = {
        "ok": error is None,
        "run_id": None,
        "new": 0,
        "gone": 0,
        "closed": [],
        "error": error,
    }
    conn = query.connect(db)
    try:
        if not tables_exist(conn):
            return result
        diff = query.diff(conn)
        run = diff.get("run")
        gone = diff.get("gone") or []
        result["run_id"] = None if run is None else run["id"]
        result["new"] = len(diff.get("new") or [])
        result["gone"] = len(gone)
        result["closed"] = [item["id"] for item in gone if item.get("closed_at") is not None]
    finally:
        conn.close()
    return result


def run_events(result: dict) -> list[Event]:
    at = now()
    run_id = result.get("run_id")
    events = [
        Event(
            kind="trawl.run_finished",
            subject=f"run:{run_id}",
            actor="system",
            at=at,
            data={
                "run_id": run_id,
                "new": result.get("new", 0),
                "gone": result.get("gone", 0),
            },
        )
    ]
    events.extend(
        Event(
            kind="trawl.job_closed",
            subject=f"job:{job_id}",
            actor="system",
            at=at,
            data={"job_id": job_id},
        )
        for job_id in result.get("closed") or ()
    )
    return events


def to_record(d: dict) -> JobRecord:
    return JobRecord(
        job_id=d["id"],
        title=d["title"],
        company=d.get("company"),
        url=d.get("url"),
        description=d.get("description"),
        location=d.get("location"),
        remote_type=d.get("remote_type") or "unknown",
        country=d.get("country"),
        salary=Salary(
            min=d.get("salary_min"),
            max=d.get("salary_max"),
            currency=d.get("salary_currency"),
        ),
        posted_at=d.get("posted_at"),
        source=d["source"],
        open=d.get("closed_at") is None,
        prefilter_score=d.get("score"),
        ghost=tuple(d.get("ghost") or ()),
    )


def get_job(conn, job_id: str) -> JobRecord | None:
    if not tables_exist(conn):
        return None
    found = query.get_job(conn, job_id)
    return None if found is None else to_record(found)


def get_job_meta(conn, job_id: str) -> dict | None:
    if not tables_exist(conn):
        return None
    found = conn.execute("SELECT * FROM jobs WHERE dedup_hash = ?", (job_id,)).fetchone()
    if found is None:
        return None
    latest = query.latest_run(conn)
    return query.job_dict(found, None if latest is None else latest["id"])


def search(conn, **filters) -> tuple[int, list[dict]]:
    if not tables_exist(conn):
        return 0, []
    return query.search_jobs(conn, **filters)


def open_jobs_by_company(conn) -> dict[str, tuple[str, int]]:
    if not tables_exist(conn):
        return {}
    found = conn.execute(
        """
        SELECT lower(trim(company)) AS key, company AS spelling, COUNT(*) AS n
        FROM jobs
        WHERE closed_at IS NULL AND company IS NOT NULL AND trim(company) <> ''
        GROUP BY 1, 2
        """
    ).fetchall()
    grouped: dict[str, list[tuple[str, int]]] = {}
    for item in found:
        grouped.setdefault(item["key"], []).append((item["spelling"], int(item["n"])))
    result: dict[str, tuple[str, int]] = {}
    for key, spellings in grouped.items():
        display, _ = max(spellings, key=lambda entry: entry[1])
        result[key] = (display, sum(count for _, count in spellings))
    return result


def diff(conn, run_id: int | None = None) -> dict:
    if not tables_exist(conn):
        return {"run": None, "new": [], "gone": []}
    return query.diff(conn, run_id)


def new_open_jobs(conn, run_id: int, *, min_prefilter: int, limit: int) -> list[JobRecord]:
    if not tables_exist(conn):
        return []
    cursor = conn.execute(
        """
        SELECT * FROM jobs
        WHERE first_run = ? AND closed_at IS NULL AND score >= ?
        ORDER BY score DESC
        LIMIT ?
        """,
        (run_id, min_prefilter, limit),
    )
    return [to_record(query.job_dict(row, run_id, with_description=True)) for row in cursor]


def jobs_by_ids(conn, job_ids: Sequence[str]) -> dict[str, dict]:
    if not tables_exist(conn) or not job_ids:
        return {}
    placeholders = ",".join("?" for _ in job_ids)
    cursor = conn.execute(f"SELECT * FROM jobs WHERE dedup_hash IN ({placeholders})", tuple(job_ids))
    latest = query.latest_run(conn)
    latest_id = None if latest is None else latest["id"]
    return {row["dedup_hash"]: query.job_dict(row, latest_id) for row in cursor}


def health(conn, runs: int = 10) -> dict:
    if not tables_exist(conn):
        return {}
    return query.source_health(conn, runs)


def stats(conn) -> dict:
    if not tables_exist(conn):
        return {}
    return query.stats(conn)


def tables_exist(conn) -> bool:
    found = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'jobs'").fetchone()
    return found is not None


def salary_stats(
    conn,
    title: str,
    country: str | None,
    currency: str | None,
    *,
    days: int = 180,
) -> MarketStats | None:
    if not tables_exist(conn):
        return None
    wanted = _title_words(title)
    if len(wanted) < 2:
        return None
    cutoff = parse(add_days(now(), -days))
    cursor = conn.execute(
        """
        SELECT title, country, salary_min, salary_max, salary_currency, posted_at, scraped_at
        FROM jobs
        WHERE salary_min IS NOT NULL OR salary_max IS NOT NULL
        """
    )
    candidates: list[tuple[float, str]] = []
    for row in cursor:
        if len(wanted & _title_words(row["title"] or "")) < 2:
            continue
        if country is not None and (row["country"] or "").casefold() != country.casefold():
            continue
        stamp = row["posted_at"] or row["scraped_at"]
        if not stamp:
            continue
        try:
            posted = parse(stamp)
        except (TypeError, ValueError):
            continue
        if posted < cutoff:
            continue
        midpoint = _midpoint(row["salary_min"], row["salary_max"])
        if midpoint is None:
            continue
        candidates.append((midpoint, row["salary_currency"] or ""))

    if not candidates:
        return None
    chosen = currency.upper() if currency is not None else _most_common_currency(candidates)
    if chosen is None:
        return None
    values = [midpoint for midpoint, item_currency in candidates if item_currency.upper() == chosen]
    if len(values) < 5:
        return None
    quartiles = statistics.quantiles(values, n=4)
    return MarketStats(
        n=len(values),
        p25=round(quartiles[0]),
        p50=round(quartiles[1]),
        p75=round(quartiles[2]),
        currency=chosen,
    )


def _title_words(value: str) -> set[str]:
    return {word for word in _WORD_RE.findall(value.casefold()) if word not in _STOP_WORDS}


def _midpoint(minimum: int | None, maximum: int | None) -> float | None:
    if minimum is not None and maximum is not None:
        return (minimum + maximum) / 2
    return minimum if minimum is not None else maximum


def _most_common_currency(candidates: list[tuple[float, str]]) -> str | None:
    counts = Counter(currency.upper() for _, currency in candidates if currency)
    if not counts:
        return None
    return counts.most_common(1)[0][0]


def _as_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else value


def _log_tail(label: str, output: str) -> None:
    log.error("command failed: %s", label)
    for line in output.splitlines()[-_LOG_LINES:]:
        log.error("%s", line)
