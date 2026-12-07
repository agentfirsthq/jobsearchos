"""Tests for config loading, context construction and project bootstrap."""

from __future__ import annotations

import shutil
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest
from jobsearchos.bootstrap import Ctx, init_project, open_ctx, web_dist
from jobsearchos.config import Config, DigestCfg, HuntCfg, MatchCfg, ServerCfg, TrawlCfg, load_config
from jobtrawl import store_schema
from jso_core.errors import InvalidInput

ROOT = Path(__file__).resolve().parents[2]


def _write_config(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def test_defaults_without_config_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("JSO_CONFIG", raising=False)

    cfg = load_config()

    assert cfg.root == tmp_path
    assert cfg.data_dir == tmp_path / "data"
    assert cfg.db_path == tmp_path / "data" / "jobsearch.db"
    assert cfg.docs_dir == tmp_path / "data" / "documents"
    assert cfg.trawl.config == str(tmp_path / "config" / "trawl.yaml")
    assert cfg.trawl.every_hours == 6
    assert cfg.trawl.heuristic_score is True
    assert cfg.match.prefilter_min == 60
    assert cfg.match.per_run == 50
    assert cfg.match.auto_evaluate is True
    assert cfg.hunt.follow_up_days == 7
    assert cfg.hunt.ghost_after_days == 21
    assert cfg.hunt.auto_prep is True
    assert cfg.digest.hour_utc == 7
    assert cfg.digest.telegram is True
    assert cfg.server.host == "127.0.0.1"
    assert cfg.server.port == 8790


def test_unknown_key_raises(tmp_path: Path) -> None:
    path = _write_config(tmp_path / "config" / "config.yaml", "bogus: 1\n")

    with pytest.raises(InvalidInput, match="bogus"):
        load_config(path)


def test_unknown_nested_key_raises(tmp_path: Path) -> None:
    path = _write_config(tmp_path / "config" / "config.yaml", "trawl:\n  bogus: 1\n")

    with pytest.raises(InvalidInput, match="bogus"):
        load_config(path)


def test_relative_paths_resolve_against_repo_root(tmp_path: Path) -> None:
    path = _write_config(
        tmp_path / "config" / "config.yaml",
        "data_dir: state\ndb_file: custom.db\ntrawl:\n  config: config/other.yaml\n",
    )

    cfg = load_config(path)

    assert cfg.root == tmp_path
    assert cfg.data_dir == tmp_path / "state"
    assert cfg.db_path == tmp_path / "state" / "custom.db"
    assert cfg.docs_dir == tmp_path / "state" / "documents"
    assert cfg.trawl.config == str(tmp_path / "config" / "other.yaml")


def test_env_path_is_used(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = _write_config(tmp_path / "config" / "config.yaml", "data_dir: env\n")
    monkeypatch.setenv("JSO_CONFIG", str(path))

    cfg = load_config()

    assert cfg.data_dir == tmp_path / "env"


def test_open_ctx_creates_tables(tmp_path: Path) -> None:
    cfg = replace(_base_config(tmp_path), db_path=Path(":memory:"))

    ctx = open_ctx(cfg)

    assert isinstance(ctx, Ctx)
    assert ctx.actor == "you"
    tables = {row["name"] for row in _fetch(ctx.conn, "SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"views", "tasks", "kv", "matches", "documents", "applications", "schema_versions"} <= tables


def test_open_ctx_upgrades_an_engine_db_without_the_search_index(tmp_path: Path) -> None:
    db_path = tmp_path / "jobsearch.db"
    with sqlite3.connect(db_path) as conn:
        conn.executescript(store_schema.SCHEMA)
    cfg = replace(_base_config(tmp_path), db_path=db_path)

    ctx = open_ctx(cfg)

    assert _fetch(ctx.conn, "SELECT name FROM sqlite_master WHERE name = 'jobs_fts'")


def test_init_project_does_not_overwrite(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    for source in (ROOT / "config").glob("*.example.*"):
        shutil.copyfile(source, config_dir / source.name)
    config_file = config_dir / "config.yaml"
    config_file.write_text("data_dir: keep\n", encoding="utf-8")

    created = init_project(tmp_path)

    assert config_file.read_text(encoding="utf-8") == "data_dir: keep\n"
    assert {path.name for path in created} == {
        "profile.md",
        "profile.yaml",
        "resume.md",
        "telegram_channels.txt",
        "trawl.yaml",
    }
    assert (config_dir / "profile.md").is_file()
    assert (config_dir / "trawl.yaml").read_text(encoding="utf-8") == (config_dir / "trawl.example.yaml").read_text(
        encoding="utf-8"
    )


def test_init_project_in_empty_directory_uses_bundled_examples(tmp_path: Path) -> None:
    created = init_project(tmp_path)

    assert {path.name for path in created} == {
        "config.yaml",
        "profile.md",
        "profile.yaml",
        "resume.md",
        "telegram_channels.txt",
        "trawl.yaml",
    }
    assert not list((tmp_path / "config").glob("*.example.*"))


def test_web_dist_prefers_project_build(tmp_path: Path) -> None:
    assert web_dist(tmp_path) == ROOT / "web" / "dist"
    local = tmp_path / "web" / "dist"
    local.mkdir(parents=True)
    (local / "index.html").write_text("<html></html>", encoding="utf-8")
    assert web_dist(tmp_path) == local


def _base_config(root: Path) -> Config:
    return Config(
        root=root,
        data_dir=root / "data",
        db_path=root / "data" / "jobsearch.db",
        docs_dir=root / "data" / "documents",
        trawl=TrawlCfg("config/trawl.yaml", 6.0, True),
        match=MatchCfg(3, 50, True),
        hunt=HuntCfg(7, 21, True),
        digest=DigestCfg(7, True),
        server=ServerCfg("127.0.0.1", 8790),
    )


def _fetch(conn: sqlite3.Connection, sql: str) -> list[dict]:
    cursor = conn.execute(sql)
    return [dict(row) for row in cursor.fetchall()]
