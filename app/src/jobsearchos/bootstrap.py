"""Context construction and project bootstrap."""

from __future__ import annotations

import shutil
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import jso_hunt
import jso_match
from jobtrawl import store_schema
from jso_core import db
from jso_core.llm import LLM, HttpLLM, llm_configured
from jso_core.profile import Profile, load_profile

from jobsearchos import views
from jobsearchos.adapters import trawl
from jobsearchos.config import Config

STEPS: list[str] = [
    """
CREATE TABLE views (
  id INTEGER PRIMARY KEY,
  object TEXT NOT NULL,
  name TEXT NOT NULL,
  config_json TEXT NOT NULL,
  position INTEGER NOT NULL DEFAULT 0,
  builtin INTEGER NOT NULL DEFAULT 0,
  UNIQUE (object, name)
);
CREATE TABLE tasks (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  subject TEXT,
  payload_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','failed')),
  actor TEXT NOT NULL,
  result_json TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT
);
CREATE INDEX tasks_status ON tasks(status, id);
CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
""",
    """
CREATE TABLE companies (
  key TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  website TEXT,
  size TEXT,
  funding TEXT,
  hq TEXT,
  linkedin TEXT,
  summary TEXT,
  sources_json TEXT NOT NULL DEFAULT '{}',
  enriched_at TEXT NOT NULL
);
""",
    """
CREATE TABLE company_logos (key TEXT PRIMARY KEY, data BLOB, source TEXT, fetched_at TEXT NOT NULL);
""",
]

_PROFILE_FILES = ("profile.md", "resume.md", "profile.yaml")


@dataclass
class Ctx:
    cfg: Config
    conn: sqlite3.Connection
    actor: str
    _llm: LLM | None = None
    _profile: Profile | None = field(default=None, init=False, repr=False)
    _profile_stamp: tuple[int | None, ...] | None = field(default=None, init=False, repr=False)

    def profile(self) -> Profile:
        config_dir = self.cfg.root / "config"
        stamp = _profile_stamp(config_dir)
        if self._profile is None or stamp != self._profile_stamp:
            self._profile = load_profile(config_dir)
            self._profile_stamp = stamp
        return self._profile

    def llm(self) -> LLM:
        if self._llm is None:
            self._llm = HttpLLM()
        return self._llm

    def llm_ready(self) -> bool:
        return self._llm is not None or llm_configured()

    def with_actor(self, actor: str) -> Ctx:
        other = Ctx(cfg=self.cfg, conn=self.conn, actor=actor, _llm=self._llm)
        other._profile = self._profile
        other._profile_stamp = self._profile_stamp
        return other


def open_ctx(cfg: Config, *, actor: str = "you") -> Ctx:
    conn = db.connect(str(cfg.db_path))
    jso_match.migrate(conn)
    jso_hunt.migrate(conn)
    db.migrate(conn, "app", STEPS)
    if trawl.tables_exist(conn):
        # The engine creates its schema when it first writes; an existing DB may predate newer engine tables.
        store_schema.migrate(conn)
    ctx = Ctx(cfg=cfg, conn=conn, actor=actor)
    views.seed_builtin(ctx)
    return ctx


_PACKAGE_DIR = Path(__file__).resolve().parent
# In a source checkout this file is app/src/jobsearchos/bootstrap.py, three levels below the repo root.
_CHECKOUT_DIR = _PACKAGE_DIR.parents[2]


def bundled_examples() -> Path:
    """Config examples shipped in the wheel, or the repo's config/ when run from a checkout."""
    packaged = _PACKAGE_DIR / "examples"
    return packaged if packaged.is_dir() else _CHECKOUT_DIR / "config"


def web_dist(root: Path) -> Path:
    """The project's own web/dist when built there, else the checkout's build."""
    local = root / "web" / "dist"
    return local if (local / "index.html").is_file() else _CHECKOUT_DIR / "web" / "dist"


def init_project(root: Path) -> list[Path]:
    config_dir = root / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    sources = sorted(config_dir.glob("*.example.*")) or sorted(bundled_examples().glob("*.example.*"))
    created: list[Path] = []
    for source in sources:
        target = config_dir / source.name.replace(".example", "", 1)
        if not target.exists():
            shutil.copyfile(source, target)
            created.append(target)
    return created


def _profile_stamp(config_dir: Path) -> tuple[int | None, ...]:
    stamp: list[int | None] = []
    for name in _PROFILE_FILES:
        path = config_dir / name
        stamp.append(path.stat().st_mtime_ns if path.exists() else None)
    return tuple(stamp)
