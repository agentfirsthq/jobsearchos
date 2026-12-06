"""Tailor a master resume and cover letter to one job, with a fact guard."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Literal, cast

from jso_core.clock import now, today
from jso_core.errors import InvalidInput, NotFound
from jso_core.llm import LLM
from jso_core.profile import Profile
from jso_core.records import Event, JobRecord

from jso_match import render, store
from jso_match.evaluate import description_text
from jso_match.prompts import TAILOR_COVER_SYSTEM, TAILOR_COVER_USER, TAILOR_RESUME_SYSTEM, TAILOR_RESUME_USER

Kind = Literal["resume", "cover_letter"]

RECENT_YEARS = 10
COVER_WORDS_MIN = 150
COVER_WORDS_MAX = 300
RETRY_NOTE = "Your previous draft broke these rules: "

NUMBER_RE = re.compile(r"(?:[$€£]\s?)?\d+(?:[.,]\d+)?%?")
YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")


def tailor(
    conn: sqlite3.Connection,
    job: JobRecord,
    profile: Profile,
    llm: LLM,
    kind: Kind,
    *,
    docs_dir: Path,
    actor: str = "system",
) -> tuple[store.Document, list[Event]]:
    match = store.get_match(conn, job.job_id)
    keywords = match.reasons.keywords if match is not None else ()
    system = TAILOR_RESUME_SYSTEM if kind == "resume" else TAILOR_COVER_SYSTEM
    template = TAILOR_RESUME_USER if kind == "resume" else TAILOR_COVER_USER
    user = template.format(**_prompt_values(job, profile, keywords))
    max_tokens = 2500 if kind == "resume" else 900

    text = _strip_fences(llm.chat_text(system, user, max_tokens=max_tokens))
    problems = check_facts(text, profile, kind)
    if problems:
        retry_user = f"{user}\n\n{RETRY_NOTE}{'; '.join(problems)}"
        text = _strip_fences(llm.chat_text(system, retry_user, max_tokens=max_tokens))
        problems = check_facts(text, profile, kind)
        if problems:
            raise InvalidInput(f"Tailored {kind} broke the fact rules: {'; '.join(problems)}")

    version = _next_version(conn, job.job_id, kind)
    pdf_path = _render(text, profile, kind, docs_dir, job.job_id, version)
    document = store.insert_document(
        conn,
        job_id=job.job_id,
        kind=kind,
        source_md=text,
        pdf_path=pdf_path,
        origin="generated",
        profile_hash=profile.hash,
        model=llm.model,
    )
    return document, [_document_event(document, actor)]


def check_facts(output_md: str, profile: Profile, kind: Kind) -> list[str]:
    if kind == "resume":
        return _check_resume(output_md, profile)
    return _check_cover_letter(output_md, profile)


def save_edit(
    conn: sqlite3.Connection,
    doc_id: int,
    source_md: str,
    profile: Profile,
    *,
    docs_dir: Path,
    actor: str = "you",
) -> tuple[store.Document, list[Event]]:
    original = store.get_document(conn, doc_id)
    if original is None:
        raise NotFound(f"document {doc_id} not found")

    version = _next_version(conn, original.job_id, original.kind)
    pdf_path = _render(source_md, profile, original.kind, docs_dir, original.job_id, version)
    document = store.insert_document(
        conn,
        job_id=original.job_id,
        kind=original.kind,
        source_md=source_md,
        pdf_path=pdf_path,
        origin="edited",
        profile_hash=profile.hash,
        model=None,
    )
    return document, [_document_event(document, actor)]


def _check_resume(output_md: str, profile: Profile) -> list[str]:
    master_headings = _headings(profile.resume_md)
    master_lines = {f"### {heading}" for heading in master_headings}
    problems: list[str] = []

    for heading in _headings(output_md):
        if f"### {heading}" not in master_lines:
            problems.append(f"heading not in the master resume: {heading}")

    output_headings = set(_headings(output_md))
    current_year = int(today()[:4])
    for heading in master_headings:
        if _is_recent(heading, current_year) and heading not in output_headings:
            problems.append(f"recent experience heading is missing: {heading}")

    problems.extend(_number_problems(output_md, profile))
    return problems


def _check_cover_letter(output_md: str, profile: Profile) -> list[str]:
    problems: list[str] = []
    words = len(output_md.split())
    if not COVER_WORDS_MIN <= words <= COVER_WORDS_MAX:
        problems.append(f"word count must be between {COVER_WORDS_MIN} and {COVER_WORDS_MAX}, got {words}")
    if "[" in output_md or "]" in output_md:
        problems.append("square brackets are not allowed")
    problems.extend(_number_problems(output_md, profile))
    return problems


def _number_problems(output_md: str, profile: Profile) -> list[str]:
    master = set(NUMBER_RE.findall(f"{profile.resume_md}\n{profile.about_md}"))
    problems: list[str] = []
    for token in NUMBER_RE.findall(output_md):
        if token not in master:
            problems.append(f"number not found in the master resume or about: {token}")
    return problems


def _headings(md: str) -> list[str]:
    return [line[4:].strip() for line in md.splitlines() if line.startswith("### ")]


def _is_recent(heading: str, current_year: int) -> bool:
    years = [int(year) for year in YEAR_RE.findall(heading)]
    return not years or max(years) >= current_year - RECENT_YEARS


def _strip_fences(text: str) -> str:
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    lines = stripped.splitlines()[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _prompt_values(job: JobRecord, profile: Profile, keywords: tuple[str, ...]) -> dict[str, str]:
    salary = job.salary
    if salary.min is None or salary.max is None or not salary.currency:
        salary_text = "not posted"
    else:
        salary_text = f"{salary.min}–{salary.max} {salary.currency}"
    return {
        "title": job.title,
        "company": job.company or "unknown",
        "location": job.location or "unknown",
        "remote_type": job.remote_type,
        "country": job.country or "unknown",
        "salary": salary_text,
        "source": job.source,
        "url": job.url or "unknown",
        "description": description_text(job.description),
        "keywords": ", ".join(keywords) if keywords else "none",
        "resume_md": profile.resume_md,
        "about_md": profile.about_md,
    }


def _next_version(conn: sqlite3.Connection, job_id: str, kind: Kind) -> int:
    _, documents = store.list_documents(conn, job_id=job_id, kind=kind)
    return documents[0].version + 1 if documents else 1


def _render(md: str, profile: Profile, kind: Kind, docs_dir: Path, job_id: str, version: int) -> str | None:
    directory = docs_dir / job_id
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{kind}-v{version}.md").write_text(md, encoding="utf-8")
    pdf = directory / f"{kind}-v{version}.pdf"
    rendered = render.render_pdf(md, pdf, kind=kind, contact=profile.contact)
    return None if rendered is None else f"{job_id}/{kind}-v{version}.pdf"


def _document_event(document: store.Document, actor: str) -> Event:
    return Event(
        kind="match.document_created",
        subject=f"match:{document.job_id}",
        actor=cast(store.Actor, actor),
        at=now(),
        data={
            "job_id": document.job_id,
            "document_id": document.id,
            "kind": document.kind,
        },
    )
