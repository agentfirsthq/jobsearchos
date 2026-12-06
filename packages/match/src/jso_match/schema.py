import sqlite3

from jso_core import db

MIGRATIONS: list[str] = [
    """
CREATE TABLE matches (
  job_id        TEXT PRIMARY KEY,
  title         TEXT NOT NULL,             -- snapshot: jobtrawl may delete stale jobs
  company       TEXT,
  score         INTEGER CHECK (score BETWEEN 1 AND 5),   -- NULL when rejected by a hard filter
  verdict       TEXT NOT NULL CHECK (verdict IN ('shortlist','later','reject')),
  stage         TEXT NOT NULL CHECK (stage IN ('filter','llm','manual')),
  reasons_json  TEXT NOT NULL,             -- see Reasons below
  profile_hash  TEXT NOT NULL,
  model         TEXT,                      -- NULL for stage 'filter' and 'manual'
  decided_by    TEXT NOT NULL CHECK (decided_by IN ('you','agent','system')),
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL
);
CREATE INDEX matches_verdict ON matches(verdict, score DESC);

CREATE TABLE documents (
  id            INTEGER PRIMARY KEY,
  job_id        TEXT NOT NULL,
  kind          TEXT NOT NULL CHECK (kind IN ('resume','cover_letter')),
  version       INTEGER NOT NULL,
  source_md     TEXT NOT NULL,
  pdf_path      TEXT,                      -- relative to docs_dir; NULL when Typst is missing
  origin        TEXT NOT NULL CHECK (origin IN ('generated','edited')),
  profile_hash  TEXT NOT NULL,
  model         TEXT,
  created_at    TEXT NOT NULL,
  UNIQUE (job_id, kind, version)
);
CREATE INDEX documents_job ON documents(job_id, kind, version DESC);
""",
]


def migrate(conn: sqlite3.Connection) -> None:
    db.migrate(conn, "match", MIGRATIONS)
