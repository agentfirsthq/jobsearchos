from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any, cast

import yaml
from jso_core.clock import now
from jso_core.errors import InvalidInput
from jso_core.llm import LLM, LLMError
from jso_core.profile import Profile
from jso_core.records import Event, JobRecord

from jso_match import store
from jso_match.filters import check as check_filters
from jso_match.prompts import EVALUATE_SYSTEM, EVALUATE_USER

log = logging.getLogger(__name__)

VERDICT_BY_SCORE: dict[int, store.Verdict] = {
    5: "shortlist",
    4: "shortlist",
    3: "later",
    2: "reject",
    1: "reject",
}

DIMENSIONS = ("role", "seniority", "stack", "location", "salary", "company")
MAX_BULLETS = 4
MAX_KEYWORDS = 15
DESCRIPTION_LIMIT = 6000


@dataclass
class EvaluateStats:
    evaluated: int = 0
    filtered: int = 0
    skipped: int = 0
    failed: int = 0
    stopped_early: bool = False


def evaluate(
    conn: sqlite3.Connection,
    job: JobRecord,
    profile: Profile,
    llm: LLM,
    *,
    actor: str = "system",
    force: bool = False,
) -> tuple[store.Match, list[Event]]:
    existing = store.get_match(conn, job.job_id)
    if existing is not None:
        if existing.stage == "manual":
            return existing, []
        if not existing.is_stale(profile.hash) and not force:
            return existing, []

    decider = cast(store.Actor, actor)
    at = now()
    created_at = existing.created_at if existing is not None else at

    failed = check_filters(job, profile.filters)
    if failed:
        match = store.Match(
            job_id=job.job_id,
            title=job.title,
            company=job.company,
            score=None,
            verdict="reject",
            stage="filter",
            reasons=store.Reasons(failed_filters=tuple(failed)),
            profile_hash=profile.hash,
            model=None,
            decided_by=decider,
            created_at=created_at,
            updated_at=at,
        )
        store.upsert_match(conn, match)
        return match, [_evaluated_event(job.job_id, actor, at, None, "reject")]

    system = EVALUATE_SYSTEM.format(
        about_md=profile.about_md,
        resume_md=profile.resume_md,
        filters_yaml=_filters_yaml(profile),
    )
    user = EVALUATE_USER.format(
        title=job.title,
        company=job.company or "unknown",
        location=job.location or "unknown",
        remote_type=job.remote_type,
        country=job.country or "unknown",
        salary=_salary_text(job),
        source=job.source,
        url=job.url or "unknown",
        description=description_text(job.description),
    )
    reply = llm.chat_json(system, user, max_tokens=600)
    score, reasons = _parse_reply(reply)
    verdict = VERDICT_BY_SCORE[score]
    match = store.Match(
        job_id=job.job_id,
        title=job.title,
        company=job.company,
        score=score,
        verdict=verdict,
        stage="llm",
        reasons=reasons,
        profile_hash=profile.hash,
        model=llm.model,
        decided_by=decider,
        created_at=created_at,
        updated_at=at,
    )
    store.upsert_match(conn, match)
    return match, [_evaluated_event(job.job_id, actor, at, score, verdict)]


def evaluate_many(
    conn: sqlite3.Connection,
    jobs: Iterable[JobRecord],
    profile: Profile,
    llm: LLM,
    *,
    limit: int = 50,
    actor: str = "system",
) -> tuple[EvaluateStats, list[Event]]:
    stats = EvaluateStats()
    events: list[Event] = []
    calls = 0

    for job in jobs:
        if llm.exhausted or calls >= limit:
            break

        existing = store.get_match(conn, job.job_id)
        skip = existing is not None and not existing.is_stale(profile.hash)
        try:
            match, job_events = evaluate(conn, job, profile, llm, actor=actor)
        except LLMError as exc:
            stats.failed += 1
            calls += 1
            log.warning("evaluate failed for job %s: %s", job.job_id, exc)
            continue

        if skip:
            stats.skipped += 1
        elif match.stage == "filter":
            stats.filtered += 1
        else:
            stats.evaluated += 1
            calls += 1
        events.extend(job_events)

    stats.stopped_early = llm.exhausted
    return stats, events


def set_verdict(
    conn: sqlite3.Connection,
    job_id: str,
    verdict: store.Verdict,
    *,
    actor: str,
    note: str = "",
    title: str | None = None,
    company: str | None = None,
    profile_hash: str,
) -> tuple[store.Match, list[Event]]:
    existing = store.get_match(conn, job_id)
    at = now()
    decider = cast(store.Actor, actor)

    if existing is not None:
        match = store.Match(
            job_id=job_id,
            title=existing.title,
            company=existing.company,
            score=existing.score,
            verdict=verdict,
            stage="manual",
            reasons=store.Reasons(
                failed_filters=existing.reasons.failed_filters,
                dimensions=dict(existing.reasons.dimensions),
                pros=existing.reasons.pros,
                cons=existing.reasons.cons,
                summary=existing.reasons.summary,
                keywords=existing.reasons.keywords,
                note=note,
            ),
            profile_hash=profile_hash,
            model=existing.model,
            decided_by=decider,
            created_at=existing.created_at,
            updated_at=at,
        )
    elif title:
        match = store.Match(
            job_id=job_id,
            title=title,
            company=company,
            score=None,
            verdict=verdict,
            stage="manual",
            reasons=store.Reasons(note=note),
            profile_hash=profile_hash,
            model=None,
            decided_by=decider,
            created_at=at,
            updated_at=at,
        )
    else:
        raise InvalidInput(f"title is required to create a match for job {job_id!r}")

    store.upsert_match(conn, match)
    return match, [_evaluated_event(job_id, actor, at, match.score, verdict)]


def _parse_reply(reply: Any) -> tuple[int, store.Reasons]:
    if not isinstance(reply, dict):
        raise LLMError(f"expected a JSON object, got {type(reply).__name__}")

    score = _parse_score(reply.get("score"))
    reasons = store.Reasons(
        dimensions=_parse_dimensions(reply.get("dimensions")),
        pros=_parse_strings(reply.get("pros"), MAX_BULLETS),
        cons=_parse_strings(reply.get("cons"), MAX_BULLETS),
        summary=_parse_text(reply.get("summary")),
        keywords=_parse_strings(reply.get("keywords"), MAX_KEYWORDS),
    )
    return score, reasons


def _parse_score(value: Any) -> int:
    if isinstance(value, bool):
        raise LLMError(f"score must be an integer from 1 to 5, got {value!r}")
    if isinstance(value, float):
        value = round(value)
    if not isinstance(value, int) or not 1 <= value <= 5:
        raise LLMError(f"score must be an integer from 1 to 5, got {value!r}")
    return value


def _parse_dimensions(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        return {}
    dimensions: dict[str, int] = {}
    for name in DIMENSIONS:
        if name not in value:
            continue
        raw = value[name]
        if isinstance(raw, bool):
            continue
        if isinstance(raw, float):
            raw = round(raw)
        if isinstance(raw, int):
            dimensions[name] = max(0, min(5, raw))
    return dimensions


def _parse_strings(value: Any, limit: int) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item).strip() for item in value[:limit])


def _parse_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _filters_yaml(profile: Profile) -> str:
    data = asdict(profile.filters)
    plain = {key: list(value) if isinstance(value, tuple) else value for key, value in data.items()}
    return yaml.safe_dump(plain, sort_keys=True).strip()


def _salary_text(job: JobRecord) -> str:
    salary = job.salary
    if salary.min is None or salary.max is None or not salary.currency:
        return "not posted"
    return f"{salary.min}–{salary.max} {salary.currency}"


def description_text(description: str | None) -> str:
    text = description or ""
    if len(text) <= DESCRIPTION_LIMIT:
        return text
    cut = text[:DESCRIPTION_LIMIT]
    boundary = cut.rfind("\n\n")
    if boundary > 0:
        return cut[:boundary].rstrip()
    return cut.rstrip()


def _evaluated_event(
    job_id: str,
    actor: str,
    at: str,
    score: int | None,
    verdict: store.Verdict,
) -> Event:
    return Event(
        kind="match.evaluated",
        subject=f"match:{job_id}",
        actor=cast(store.Actor, actor),
        at=at,
        data={"job_id": job_id, "score": score, "verdict": verdict},
    )
