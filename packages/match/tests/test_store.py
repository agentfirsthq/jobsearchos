from __future__ import annotations

import sqlite3

from jso_core import db
from jso_match import schema, store


def connect() -> sqlite3.Connection:
    conn = db.connect(":memory:")
    schema.migrate(conn)
    return conn


def make_match(job_id: str = "j1", **overrides) -> store.Match:
    data = {
        "job_id": job_id,
        "title": "Senior Engineer",
        "company": "Acme",
        "score": 4,
        "verdict": "shortlist",
        "stage": "llm",
        "reasons": store.Reasons(dimensions={"role": 5}, summary="good fit"),
        "profile_hash": "hash-1",
        "model": "test-model",
        "decided_by": "agent",
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
    }
    data.update(overrides)
    return store.Match(**data)


def test_migrate_twice() -> None:
    conn = connect()
    schema.migrate(conn)
    tables = {row["name"] for row in db.rows(conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'"))}
    assert {"matches", "documents"} <= tables
    assert conn.execute("SELECT version FROM schema_versions WHERE package = 'match'").fetchone()[0] == 1


def test_upsert_and_get_roundtrip() -> None:
    conn = connect()
    store.upsert_match(conn, make_match())
    found = store.get_match(conn, "j1")
    assert found is not None
    assert found.reasons.dimensions == {"role": 5}
    assert found.reasons.summary == "good fit"
    assert found.to_dict()["reasons"]["pros"] == []
    assert store.get_match(conn, "missing") is None


def test_upsert_keeps_created_at() -> None:
    conn = connect()
    store.upsert_match(conn, make_match(created_at="2026-01-01T00:00:00Z", updated_at="2026-01-02T00:00:00Z"))
    store.upsert_match(
        conn,
        make_match(score=5, created_at="2026-02-01T00:00:00Z", updated_at="2026-02-02T00:00:00Z"),
    )
    found = store.get_match(conn, "j1")
    assert found is not None
    assert found.created_at == "2026-01-01T00:00:00Z"
    assert found.updated_at == "2026-02-02T00:00:00Z"
    assert found.score == 5
    assert store.list_matches(conn)[0] == 1


def _seed(conn: sqlite3.Connection) -> None:
    store.upsert_match(conn, make_match("a", score=5, verdict="shortlist", profile_hash="fresh", updated_at="1"))
    store.upsert_match(conn, make_match("b", score=3, verdict="later", profile_hash="old", updated_at="3"))
    store.upsert_match(conn, make_match("c", score=None, verdict="reject", profile_hash="old", updated_at="2"))
    store.upsert_match(
        conn,
        make_match("d", score=None, verdict="reject", stage="manual", profile_hash="old", updated_at="4"),
    )


def test_list_matches_verdict_filter() -> None:
    conn = connect()
    _seed(conn)
    total, found = store.list_matches(conn, verdict="reject")
    assert total == 2
    assert [m.job_id for m in found] == ["d", "c"]


def test_list_matches_min_score_filter() -> None:
    conn = connect()
    _seed(conn)
    total, found = store.list_matches(conn, min_score=4)
    assert total == 1
    assert [m.job_id for m in found] == ["a"]


def test_list_matches_stale_for_filter() -> None:
    conn = connect()
    _seed(conn)
    stale = store.list_matches(conn, stale_for="fresh")[1]
    assert [m.job_id for m in stale] == ["b", "c"]
    assert all(m.is_stale("fresh") for m in stale)


def test_list_matches_job_ids_filter() -> None:
    conn = connect()
    _seed(conn)
    total, found = store.list_matches(conn, job_ids=["a", "c", "zzz"])
    assert total == 2
    assert {m.job_id for m in found} == {"a", "c"}
    assert store.list_matches(conn, job_ids=[]) == (0, [])


def test_list_matches_sorts_by_score_desc_nulls_last() -> None:
    conn = connect()
    _seed(conn)
    found = store.list_matches(conn, sort="score")[1]
    assert [m.job_id for m in found] == ["a", "b", "d", "c"]


def test_list_matches_sorts_by_updated() -> None:
    conn = connect()
    _seed(conn)
    found = store.list_matches(conn, sort="updated")[1]
    assert [m.job_id for m in found] == ["d", "b", "c", "a"]


def test_list_matches_limit_offset() -> None:
    conn = connect()
    _seed(conn)
    total, found = store.list_matches(conn, limit=2, offset=1)
    assert total == 4
    assert [m.job_id for m in found] == ["b", "d"]


def test_matched_job_ids_excludes_stale() -> None:
    conn = connect()
    _seed(conn)
    assert store.matched_job_ids(conn, "fresh") == {"a", "d"}


def test_document_versions_increment_per_job_and_kind() -> None:
    conn = connect()
    first = store.insert_document(
        conn,
        job_id="j1",
        kind="resume",
        source_md="# one",
        pdf_path=None,
        origin="generated",
        profile_hash="h",
        model="m",
    )
    second = store.insert_document(
        conn,
        job_id="j1",
        kind="resume",
        source_md="# two",
        pdf_path="j1/resume-2.pdf",
        origin="edited",
        profile_hash="h",
        model=None,
    )
    letter = store.insert_document(
        conn,
        job_id="j1",
        kind="cover_letter",
        source_md="hi",
        pdf_path=None,
        origin="generated",
        profile_hash="h",
        model="m",
    )
    other_job = store.insert_document(
        conn,
        job_id="j2",
        kind="resume",
        source_md="# other",
        pdf_path=None,
        origin="generated",
        profile_hash="h",
        model="m",
    )
    assert (first.version, second.version) == (1, 2)
    assert letter.version == 1
    assert other_job.version == 1
    fetched = store.get_document(conn, second.id)
    assert fetched is not None
    assert fetched.source_md == "# two"
    assert fetched.origin == "edited"


def test_list_documents_latest_only() -> None:
    conn = connect()
    for version_md in ("# one", "# two"):
        store.insert_document(
            conn,
            job_id="j1",
            kind="resume",
            source_md=version_md,
            pdf_path=None,
            origin="generated",
            profile_hash="h",
            model="m",
        )
    store.insert_document(
        conn,
        job_id="j1",
        kind="cover_letter",
        source_md="hi",
        pdf_path=None,
        origin="generated",
        profile_hash="h",
        model="m",
    )
    store.insert_document(
        conn,
        job_id="j2",
        kind="resume",
        source_md="# other",
        pdf_path=None,
        origin="generated",
        profile_hash="h",
        model="m",
    )

    total, latest = store.list_documents(conn)
    assert total == 3
    assert {(d.job_id, d.kind): d.version for d in latest} == {
        ("j1", "resume"): 2,
        ("j1", "cover_letter"): 1,
        ("j2", "resume"): 1,
    }

    total, all_docs = store.list_documents(conn, latest_only=False)
    assert total == 4
    assert len(all_docs) == 4


def test_list_documents_filters() -> None:
    conn = connect()
    for kind in ("resume", "cover_letter"):
        store.insert_document(
            conn,
            job_id="j1",
            kind=kind,
            source_md="x",
            pdf_path=None,
            origin="generated",
            profile_hash="h",
            model="m",
        )
    total, found = store.list_documents(conn, job_id="j1", kind="cover_letter")
    assert total == 1
    assert found[0].kind == "cover_letter"
    assert store.list_documents(conn, job_id="zzz") == (0, [])
