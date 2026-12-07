"""Tests for editing config.yaml in place."""

from __future__ import annotations

import yaml
from jobsearchos.settings import set_value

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
