"""Interview prep packs: generation, validation, rendering and storage."""

import sqlite3
from typing import Any, Literal

from jso_core.clock import now
from jso_core.db import dumps, row, rows, transaction
from jso_core.errors import InvalidInput, NotFound
from jso_core.llm import LLM, LLMError
from jso_core.profile import Profile
from jso_core.records import Event, JobRecord

from jso_hunt.prompts import PREP_SYSTEM
from jso_hunt.store import ACTORS, Prep, add_event, get_application, list_events

PrepStage = Literal["screening", "interview", "final"]

_STAGES: frozenset[str] = frozenset({"screening", "interview", "final"})
_MIN_QUESTIONS = 8
_MAX_QUESTIONS = 15
_DESCRIPTION_LIMIT = 6000
_TIMELINE_LIMIT = 20


def build_prep(
    conn: sqlite3.Connection,
    app_id: int,
    job: JobRecord,
    profile: Profile,
    llm: LLM,
    stage: PrepStage,
    *,
    actor: str = "system",
) -> tuple[Prep, list[Event]]:
    _check_stage(stage)
    _check_actor(actor)
    if get_application(conn, app_id) is None:
        raise NotFound(f"application {app_id}")

    user = _user_message(conn, app_id, job, profile)
    pack = _validated(llm.chat_json(PREP_SYSTEM, user), profile)
    if len(pack["likely_questions"]) < _MIN_QUESTIONS:
        retry = f"{user}\n\nReturn 8 to 15 likely_questions this time."
        pack = _validated(llm.chat_json(PREP_SYSTEM, retry), profile)
    count = len(pack["likely_questions"])
    if count < _MIN_QUESTIONS:
        raise LLMError(f"prep pack has {count} likely_questions, need at least {_MIN_QUESTIONS}")
    markdown = render_pack(pack)
    stamp = now()
    with transaction(conn):
        cur = conn.execute(
            """
            INSERT INTO prep (application_id, stage, pack_json, pack_md, model, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (app_id, stage, dumps(pack), markdown, getattr(llm, "model", None), stamp),
        )
        prep_id = int(cur.lastrowid)
        add_event(conn, app_id, "prep_created", actor, {"prep_id": prep_id, "stage": stage}, at=stamp)
        found = row(conn.execute("SELECT * FROM prep WHERE id = ?", (prep_id,)))

    if found is None:
        raise NotFound(f"prep {prep_id}")
    event = Event(
        kind="hunt.prep_created",
        subject=f"application:{app_id}",
        actor=actor,
        at=stamp,
        data={"application_id": app_id, "prep_id": prep_id, "stage": stage},
    )
    return _prep(found), [event]


def latest_prep(conn: sqlite3.Connection, app_id: int, stage: PrepStage | None = None) -> Prep | None:
    if stage is None:
        found = row(
            conn.execute(
                "SELECT * FROM prep WHERE application_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
                (app_id,),
            )
        )
    else:
        _check_stage(stage)
        found = row(
            conn.execute(
                """
                SELECT * FROM prep
                WHERE application_id = ? AND stage = ?
                ORDER BY created_at DESC, id DESC
                LIMIT 1
                """,
                (app_id, stage),
            )
        )
    return None if found is None else _prep(found)


def list_prep(conn: sqlite3.Connection, app_id: int) -> list[Prep]:
    found = rows(
        conn.execute(
            "SELECT * FROM prep WHERE application_id = ? ORDER BY created_at ASC, id ASC",
            (app_id,),
        )
    )
    return [_prep(item) for item in found]


def render_pack(pack: dict[str, Any]) -> str:
    lines = [
        "## Company",
        "",
        _text(pack.get("company_brief")),
        "",
        "## Role",
        "",
        _text(pack.get("role_summary")),
        "",
        "## Pitch",
        "",
        _text(pack.get("pitch")),
        "",
        "## Likely questions",
        "",
    ]
    for index, question in enumerate(pack.get("likely_questions") or [], start=1):
        lines.append(f"{index}. {_text(question.get('q'))}")
        lines.append(f"   *Why:* {_text(question.get('why'))}")
        lines.append(f"   *Hint:* {_text(question.get('answer_hint'))}")
        lines.append("")

    lines.extend(["## Stories to use", ""])
    story_map = pack.get("story_map") or []
    if story_map:
        lines.extend(f"- {_text(item.get('requirement'))} -> {_text(item.get('story'))}" for item in story_map)
    else:
        lines.append("No stories mapped.")
    lines.append("")

    lines.extend(["## Questions to ask", ""])
    questions = pack.get("questions_to_ask") or []
    lines.extend(f"- {_text(item)}" for item in questions)
    if not questions:
        lines.append("No questions drafted.")

    red_flags = pack.get("red_flags") or []
    if red_flags:
        lines.extend(["", "## Red flags", ""])
        lines.extend(f"- {_text(item)}" for item in red_flags)

    return "\n".join(lines).strip() + "\n"


def _user_message(conn: sqlite3.Connection, app_id: int, job: JobRecord, profile: Profile) -> str:
    parts = ["## Job", _job_block(job), "## Stories"]
    stories = profile.stories()
    if stories:
        for title, body in stories:
            parts.append(f"### {title}")
            parts.append(body)
    else:
        parts.append("No stories provided.")

    parts.extend(["## Resume", profile.resume_md, "## Timeline"])
    entries = list_events(conn, app_id)[-_TIMELINE_LIMIT:]
    if entries:
        parts.extend(_timeline_line(entry) for entry in entries)
    else:
        parts.append("No timeline notes yet.")
    return "\n\n".join(parts)


def _job_block(job: JobRecord) -> str:
    salary = "not posted"
    if job.salary.min is not None and job.salary.max is not None and job.salary.currency:
        salary = f"{job.salary.min}–{job.salary.max} {job.salary.currency}"
    lines = [
        f"Job id: {job.job_id}",
        f"Title: {job.title}",
        f"Company: {job.company or 'unknown'}",
        f"Location: {job.location or 'unknown'}",
        f"Remote: {job.remote_type}",
        f"Country: {job.country or 'unknown'}",
        f"Salary: {salary}",
        f"Source: {job.source}",
        f"URL: {job.url or 'unknown'}",
    ]
    if job.description:
        lines.extend(["", _description(job.description)])
    return "\n".join(lines)


def _description(text: str) -> str:
    if len(text) <= _DESCRIPTION_LIMIT:
        return text
    cut = text[:_DESCRIPTION_LIMIT]
    boundary = cut.rfind("\n\n")
    return (cut[:boundary] if boundary > 0 else cut).rstrip()


def _timeline_line(entry: Any) -> str:
    data = entry.data if isinstance(entry.data, dict) else {}
    text = data.get("text")
    detail = text if text else dumps(data)
    return f"- {entry.at} {entry.type} [{entry.actor}] {detail}"


def _validated(raw: dict[str, Any], profile: Profile) -> dict[str, Any]:
    titles = {title.casefold() for title, _ in profile.stories()}
    story_map: list[dict[str, str]] = []
    for item in raw.get("story_map") or []:
        if not isinstance(item, dict):
            continue
        story = _text(item.get("story"))
        if story.casefold() in titles:
            story_map.append({"requirement": _text(item.get("requirement")), "story": story})

    questions: list[dict[str, str]] = []
    for item in raw.get("likely_questions") or []:
        if isinstance(item, dict):
            questions.append(
                {
                    "q": _text(item.get("q")),
                    "why": _text(item.get("why")),
                    "answer_hint": _text(item.get("answer_hint")),
                }
            )

    return {
        "company_brief": _text(raw.get("company_brief")),
        "role_summary": _text(raw.get("role_summary")),
        "pitch": _text(raw.get("pitch")),
        "likely_questions": questions[:_MAX_QUESTIONS],
        "story_map": story_map,
        "questions_to_ask": [_text(item) for item in raw.get("questions_to_ask") or []],
        "red_flags": [_text(item) for item in raw.get("red_flags") or []],
    }


def _prep(found: dict[str, Any]) -> Prep:
    return Prep(
        id=found["id"],
        application_id=found["application_id"],
        stage=found["stage"],
        pack=found["pack"] or {},
        pack_md=found["pack_md"],
        model=found["model"],
        created_at=found["created_at"],
    )


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _check_stage(stage: str) -> None:
    if stage not in _STAGES:
        raise InvalidInput(f"unknown prep stage: {stage}")


def _check_actor(actor: str) -> None:
    if actor not in ACTORS:
        raise InvalidInput(f"unknown actor: {actor}")
