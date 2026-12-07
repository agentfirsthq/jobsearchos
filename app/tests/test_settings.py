"""Tests for editing config.yaml in place."""

from __future__ import annotations

import sqlite3

import pytest
import yaml
from jobsearchos.config import load_config
from jobsearchos.settings import set_value, settings_get, settings_save
from jso_core.errors import InvalidInput

SOURCE = """data_dir: data
trawl:
  every_hours: 6
  heuristic_score: true            # run the heuristic after collect
match:
  prefilter_min: 60                # score needed before an LLM call
"""


def test_set_value_keeps_comments_and_adds_missing_keys() -> None:
    text = set_value(SOURCE, "match", "prefilter_min", 75)
    text = set_value(text, "trawl", "heuristic_score", False)
    text = set_value(text, "match", "per_run", 20)
    text = set_value(text, "digest", "hour_utc", 9)

    assert "  prefilter_min: 75                # score needed before an LLM call" in text
    assert "  heuristic_score: false           # run the heuristic after collect" in text
    assert yaml.safe_load(text) == {
        "data_dir": "data",
        "trawl": {"every_hours": 6, "heuristic_score": False},
        "match": {"prefilter_min": 75, "per_run": 20},
        "digest": {"hour_utc": 9},
    }


def _language_setup(tmp_path, trawl_text: str):
    (tmp_path / "config").mkdir()
    config_file = tmp_path / "config" / "config.yaml"
    config_file.write_text("trawl:\n  config: config/trawl.yaml\n", encoding="utf-8")
    (tmp_path / "config" / "trawl.yaml").write_text(trawl_text, encoding="utf-8")
    cfg = load_config(config_file)
    cfg.db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute("CREATE TABLE rejected (dedup_hash TEXT PRIMARY KEY, reason TEXT)")
        conn.executemany("INSERT INTO rejected VALUES (?, ?)", [("a", "language"), ("b", "dev_only")])
    return cfg


def test_job_languages_round_trip_and_forget_language_rejections(tmp_path) -> None:
    cfg = _language_setup(tmp_path, "filter:\n  # keep these\n  keep_languages: [en, ru]\n  dev_only: true\n")
    assert settings_get(cfg)["languages"] == ["en", "ru"]

    result = settings_save(cfg, {"languages": ["pl", "en", "ru"]})

    assert result["languages"] == ["en", "pl", "ru"]
    trawl = (tmp_path / "config" / "trawl.yaml").read_text(encoding="utf-8")
    assert "  # keep these\n  keep_languages: [en, pl, ru]\n  dev_only: true" in trawl
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute("SELECT dedup_hash FROM rejected").fetchall() == [("b",)]

    with pytest.raises(InvalidInput):
        settings_save(cfg, {"languages": ["english"]})


def test_job_languages_follow_jobtrawl_defaults(tmp_path) -> None:
    assert settings_get(_language_setup(tmp_path, "sources: {}\n"))["languages"] == ["en"]
