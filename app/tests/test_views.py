"""Tests for saved views."""

from __future__ import annotations

from pathlib import Path

import pytest
from jobsearchos.bootstrap import open_ctx
from jobsearchos.config import Config, DigestCfg, HuntCfg, MatchCfg, ServerCfg, TrawlCfg
from jobsearchos.views import (
    create_view,
    delete_view,
    get_view,
    list_views,
    seed_builtin,
    update_view,
)
from jso_core.errors import Conflict, NotFound


def _config(root: Path) -> Config:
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


@pytest.fixture
def ctx(tmp_path: Path):
    context = open_ctx(_config(tmp_path))
    try:
        yield context
    finally:
        context.conn.close()


def test_open_ctx_seeds_builtin_views(ctx) -> None:
    for object_name in ("jobs", "shortlist", "pipeline", "people", "documents", "companies"):
        assert list_views(ctx, object_name), object_name


def test_seed_builtin_is_idempotent(ctx) -> None:
    seed_builtin(ctx)
    seed_builtin(ctx)

    jobs = list_views(ctx, "jobs")
    assert [view["name"] for view in jobs] == [
        "All open",
        "New since last run",
        "Remote EU",
        "Prefilter passed",
        "Hide ghosts",
    ]
    assert all(view["builtin"] for view in jobs)
    assert list_views(ctx, "shortlist")[0]["config"]["filters"] == {
        "verdict": "shortlist",
        "has_application": False,
    }
    assert list_views(ctx, "pipeline")[0]["config"]["mode"] == "board"


def test_builtin_view_cannot_be_edited(ctx) -> None:
    seed_builtin(ctx)
    view = list_views(ctx, "jobs")[0]

    with pytest.raises(Conflict):
        update_view(ctx, view["id"], name="Renamed")
    with pytest.raises(Conflict):
        delete_view(ctx, view["id"])


def test_custom_view_lifecycle(ctx) -> None:
    config = {
        "mode": "table",
        "filters": {"min_score": 4},
        "sort": "score",
        "columns": ["title", "score"],
        "group_by": None,
    }

    created = create_view(ctx, "jobs", "Great fits", config)
    assert created["builtin"] is False
    assert get_view(ctx, created["id"]) == created

    updated = update_view(ctx, created["id"], name="Best fits", position=3)
    assert updated["name"] == "Best fits"
    assert updated["position"] == 3

    delete_view(ctx, created["id"])
    assert get_view(ctx, created["id"]) is None
    with pytest.raises(NotFound):
        delete_view(ctx, created["id"])
