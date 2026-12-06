from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from jso_core import db
from jso_core.clock import now

Verdict = Literal["shortlist", "later", "reject"]
Stage = Literal["filter", "llm", "manual"]
Actor = Literal["you", "agent", "system"]
DocumentKind = Literal["resume", "cover_letter"]
Origin = Literal["generated", "edited"]


@dataclass(frozen=True, slots=True)
class Reasons:
    failed_filters: tuple[str, ...] = ()
    dimensions: dict[str, int] = field(default_factory=dict)
    pros: tuple[str, ...] = ()
    cons: tuple[str, ...] = ()
    summary: str = ""
    keywords: tuple[str, ...] = ()
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "failed_filters": list(self.failed_filters),
            "dimensions": dict(self.dimensions),
            "pros": list(self.pros),
            "cons": list(self.cons),
            "summary": self.summary,
            "keywords": list(self.keywords),
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Reasons:
        if not data:
            return cls()
        return cls(
            failed_filters=tuple(data.get("failed_filters", ())),
            dimensions=dict(data.get("dimensions", {})),
            pros=tuple(data.get("pros", ())),
            cons=tuple(data.get("cons", ())),
            summary=data.get("summary", ""),
            keywords=tuple(data.get("keywords", ())),
            note=data.get("note", ""),
        )


@dataclass(frozen=True, slots=True)
class Match:
    job_id: str
    title: str
    company: str | None
    score: int | None
    verdict: Verdict
    stage: Stage
    reasons: Reasons
    profile_hash: str
    model: str | None
    decided_by: Actor
    created_at: str
    updated_at: str

    def is_stale(self, current_hash: str) -> bool:
        return self.stage != "manual" and self.profile_hash != current_hash

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "title": self.title,
            "company": self.company,
            "score": self.score,
            "verdict": self.verdict,
            "stage": self.stage,
            "reasons": self.reasons.to_dict(),
            "profile_hash": self.profile_hash,
            "model": self.model,
            "decided_by": self.decided_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True, slots=True)
class Document:
    id: int
    job_id: str
    kind: DocumentKind
    version: int
    source_md: str
    pdf_path: str | None
    origin: Origin
    profile_hash: str
    model: str | None
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "job_id": self.job_id,
            "kind": self.kind,
            "version": self.version,
            "source_md": self.source_md,
            "pdf_path": self.pdf_path,
            "origin": self.origin,
            "profile_hash": self.profile_hash,
            "model": self.model,
            "created_at": self.created_at,
        }


def upsert_match(conn: sqlite3.Connection, m: Match) -> None:
    with db.transaction(conn):
        conn.execute(
            """
            INSERT INTO matches (
                job_id, title, company, score, verdict, stage, reasons_json,
                profile_hash, model, decided_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                title = excluded.title,
                company = excluded.company,
                score = excluded.score,
                verdict = excluded.verdict,
                stage = excluded.stage,
                reasons_json = excluded.reasons_json,
                profile_hash = excluded.profile_hash,
                model = excluded.model,
                decided_by = excluded.decided_by,
                updated_at = excluded.updated_at
            """,
            (
                m.job_id,
                m.title,
                m.company,
                m.score,
                m.verdict,
                m.stage,
                db.dumps(m.reasons.to_dict()),
                m.profile_hash,
                m.model,
                m.decided_by,
                m.created_at,
                m.updated_at,
            ),
        )


def get_match(conn: sqlite3.Connection, job_id: str) -> Match | None:
    found = db.row(conn.execute("SELECT * FROM matches WHERE job_id = ?", (job_id,)))
    return None if found is None else _match_from_row(found)


def list_matches(
    conn: sqlite3.Connection,
    *,
    verdict: Verdict | None = None,
    min_score: int | None = None,
    stale_for: str | None = None,
    job_ids: Sequence[str] | None = None,
    sort: Literal["score", "updated"] = "score",
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[Match]]:
    where, params = _match_where(verdict, min_score, stale_for, job_ids)
    if job_ids is not None and not job_ids:
        return 0, []
    total = int(conn.execute(f"SELECT COUNT(*) FROM matches{where}", params).fetchone()[0])
    order = "score DESC NULLS LAST, updated_at DESC" if sort == "score" else "updated_at DESC, score DESC"
    found = db.rows(
        conn.execute(
            f"SELECT * FROM matches{where} ORDER BY {order}, job_id LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
    )
    return total, [_match_from_row(row) for row in found]


def matched_job_ids(conn: sqlite3.Connection, profile_hash: str) -> set[str]:
    cur = conn.execute(
        "SELECT job_id FROM matches WHERE stage = 'manual' OR profile_hash = ?",
        (profile_hash,),
    )
    return {str(row["job_id"]) for row in cur.fetchall()}


def insert_document(
    conn: sqlite3.Connection,
    *,
    job_id: str,
    kind: str,
    source_md: str,
    pdf_path: str | None,
    origin: str,
    profile_hash: str,
    model: str | None,
) -> Document:
    created_at = now()
    with db.transaction(conn):
        found = conn.execute(
            "SELECT COALESCE(MAX(version), 0) FROM documents WHERE job_id = ? AND kind = ?",
            (job_id, kind),
        ).fetchone()
        version = int(found[0]) + 1
        cur = conn.execute(
            """
            INSERT INTO documents (
                job_id, kind, version, source_md, pdf_path, origin, profile_hash, model, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (job_id, kind, version, source_md, pdf_path, origin, profile_hash, model, created_at),
        )
        doc_id = int(cur.lastrowid)
    document = get_document(conn, doc_id)
    assert document is not None
    return document


def get_document(conn: sqlite3.Connection, doc_id: int) -> Document | None:
    found = db.row(conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)))
    return None if found is None else _document_from_row(found)


def list_documents(
    conn: sqlite3.Connection,
    *,
    job_id: str | None = None,
    kind: str | None = None,
    latest_only: bool = True,
    limit: int = 100,
    offset: int = 0,
) -> tuple[int, list[Document]]:
    conditions: list[str] = []
    params: list[Any] = []
    if job_id is not None:
        conditions.append("job_id = ?")
        params.append(job_id)
    if kind is not None:
        conditions.append("kind = ?")
        params.append(kind)
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    source = "documents"
    if latest_only:
        source = (
            "(SELECT d.* FROM documents d JOIN ("
            "SELECT job_id, kind, MAX(version) AS version FROM documents GROUP BY job_id, kind"
            ") latest ON latest.job_id = d.job_id AND latest.kind = d.kind AND latest.version = d.version)"
        )
    total = int(conn.execute(f"SELECT COUNT(*) FROM {source}{where}", params).fetchone()[0])
    found = db.rows(
        conn.execute(
            f"SELECT * FROM {source}{where} ORDER BY job_id, kind, version DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
    )
    return total, [_document_from_row(row) for row in found]


def _match_where(
    verdict: Verdict | None,
    min_score: int | None,
    stale_for: str | None,
    job_ids: Sequence[str] | None,
) -> tuple[str, list[Any]]:
    conditions: list[str] = []
    params: list[Any] = []
    if verdict is not None:
        conditions.append("verdict = ?")
        params.append(verdict)
    if min_score is not None:
        conditions.append("score >= ?")
        params.append(min_score)
    if stale_for is not None:
        conditions.append("stage != 'manual' AND profile_hash != ?")
        params.append(stale_for)
    if job_ids is not None:
        conditions.append(f"job_id IN ({', '.join('?' * len(job_ids))})")
        params.extend(job_ids)
    return (f" WHERE {' AND '.join(conditions)}" if conditions else ""), params


def _match_from_row(row: dict[str, Any]) -> Match:
    return Match(
        job_id=row["job_id"],
        title=row["title"],
        company=row["company"],
        score=row["score"],
        verdict=row["verdict"],
        stage=row["stage"],
        reasons=Reasons.from_dict(row["reasons"]),
        profile_hash=row["profile_hash"],
        model=row["model"],
        decided_by=row["decided_by"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _document_from_row(row: dict[str, Any]) -> Document:
    return Document(
        id=row["id"],
        job_id=row["job_id"],
        kind=row["kind"],
        version=row["version"],
        source_md=row["source_md"],
        pdf_path=row["pdf_path"],
        origin=row["origin"],
        profile_hash=row["profile_hash"],
        model=row["model"],
        created_at=row["created_at"],
    )
