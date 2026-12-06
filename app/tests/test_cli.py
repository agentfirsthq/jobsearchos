"""Tests for the command line entry point."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from jobsearchos import cli
from jobtrawl.models import NormalizedJob
from jobtrawl.store import Store
from jso_core.llm import FakeLLM

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    config = tmp_path / "config"
    config.mkdir()
    for source in (ROOT / "config").glob("*.example.*"):
        shutil.copyfile(source, config / source.name)
    return tmp_path


@pytest.fixture(autouse=True)
def fake_llm(monkeypatch: pytest.MonkeyPatch) -> FakeLLM:
    llm = FakeLLM([])
    monkeypatch.setattr(cli, "_llm_factory", lambda: llm)
    return llm


def _config(project: Path) -> Path:
    return project / "config" / "config.yaml"


def _run(project: Path, *args: str) -> int:
    return cli.main(["--config", str(_config(project)), *args])


def _run_json(project: Path, *args: str, capsys: pytest.CaptureFixture[str]) -> dict:
    code = _run(project, "--json", *args)
    assert code == 0
    return json.loads(capsys.readouterr().out)


def _seed_job(project: Path, external_id: str = "a1") -> str:
    job = NormalizedJob(
        external_id=external_id,
        source="ats",
        title="Python Engineer",
        company="Acme",
        url=f"https://example.com/{external_id}",
        description="Build backend services in Python.",
        location="Berlin",
        country="Germany",
    )
    store = Store(str(project / "data" / "jobsearch.db"))
    try:
        run_id = store.start_run()
        store.upsert_many([job], run_id=run_id)
        store.finish_run(run_id, seen=1, new=1, gone=0)
    finally:
        store.close()
    return job.dedup_hash


def test_init_copies_configs_and_migrates(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(project, "init") == 0

    out = capsys.readouterr().out
    assert (project / "config" / "config.yaml").is_file()
    assert (project / "config" / "profile.md").is_file()
    assert (project / "data" / "jobsearch.db").is_file()
    assert "jso trawl run" in out


def test_init_json_shape(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    payload = _run_json(project, "init", capsys=capsys)

    assert payload["root"] == str(project)
    assert len(payload["created"]) == 5
    assert payload["db"] == str(project / "data" / "jobsearch.db")


def test_hunt_add_status_list(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(project, "init") == 0
    capsys.readouterr()
    job_id = _seed_job(project)

    added = _run_json(project, "hunt", "add", job_id, "--channel", "referral", capsys=capsys)

    assert added["job_id"] == job_id
    assert added["status"] == "applied"
    assert added["channel"] == "referral"
    app_id = added["id"]

    updated = _run_json(
        project,
        "hunt",
        "status",
        str(app_id),
        "interview",
        "--note",
        "phone screen",
        capsys=capsys,
    )

    assert updated["id"] == app_id
    assert updated["status"] == "interview"

    listed = _run_json(project, "hunt", "list", capsys=capsys)

    assert listed["total"] == 1
    assert listed["items"][0]["id"] == app_id
    assert listed["items"][0]["status"] == "interview"


def test_hunt_add_human_output(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(project, "init") == 0
    capsys.readouterr()
    job_id = _seed_job(project)

    assert _run(project, "hunt", "add", job_id) == 0
    assert _run(project, "hunt", "list") == 0

    out = capsys.readouterr().out
    assert "Acme" in out
    assert "1 total" in out


def test_match_verdict_and_list(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(project, "init") == 0
    capsys.readouterr()
    job_id = _seed_job(project)

    verdict = _run_json(
        project,
        "match",
        "verdict",
        job_id,
        "shortlist",
        "--note",
        "great fit",
        capsys=capsys,
    )

    assert verdict == {"updated": 1}

    listed = _run_json(project, "match", "list", capsys=capsys)

    assert listed["total"] == 1
    assert listed["items"][0]["job_id"] == job_id
    assert listed["items"][0]["verdict"] == "shortlist"


def test_not_found_exit_code(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(project, "init") == 0
    capsys.readouterr()

    code = _run(project, "hunt", "show", "999")
    captured = capsys.readouterr()

    assert code == 1
    assert captured.out == ""
    assert "application 999" in captured.err


def test_usage_error_exit_code(project: Path) -> None:
    assert _run(project, "hunt", "status", "1", "not-a-status") == 2
