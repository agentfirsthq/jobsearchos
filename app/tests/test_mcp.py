"""Tests for the MCP server tools."""

from __future__ import annotations

import io
import json
from pathlib import Path

import httpx
from jobsearchos import logos
from jobsearchos.bootstrap import open_ctx
from jobsearchos.config import Config, DigestCfg, HuntCfg, MatchCfg, ServerCfg, TrawlCfg
from jobsearchos.mcp_server import build_tools
from jobtrawl.models import NormalizedJob
from jobtrawl.store import Store
from jso_core.mcp import handle
from PIL import Image

EXPECTED = {
    "trawl_search",
    "trawl_get",
    "trawl_new",
    "trawl_health",
    "trawl_run",
    "match_evaluate",
    "match_shortlist",
    "match_set_verdict",
    "match_tailor",
    "match_documents",
    "hunt_apply",
    "hunt_update",
    "hunt_pipeline",
    "hunt_application",
    "hunt_due",
    "hunt_prep",
    "hunt_offers",
    "hunt_contacts",
    "os_today",
    "os_search",
    "os_timeline",
    "os_task",
    "os_profile",
    "os_market",
    "os_insights",
    "os_agent_activity",
    "os_company_queue",
    "os_company_get",
    "os_company_save",
}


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


def _write_profile(root: Path) -> None:
    config = root / "config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "profile.md").write_text("# About\n\nEngineer.\n", encoding="utf-8")
    (config / "resume.md").write_text("# Resume\n\nPython, Postgres.\n", encoding="utf-8")
    (config / "profile.yaml").write_text("filters:\n  roles: []\n", encoding="utf-8")


def _seed_jobs(root: Path) -> str:
    job = NormalizedJob(
        external_id="a1",
        source="ats",
        title="Python Engineer",
        company="Acme",
        url="https://example.com/a1",
        description="Build backend services in Python.",
        location="Berlin",
        country="Germany",
    )
    store = Store(str(root / "data" / "jobsearch.db"))
    try:
        run_id = store.start_run()
        store.upsert_many([job], run_id=run_id)
        store.finish_run(run_id, seen=1, new=1, gone=0)
    finally:
        store.close()
    return job.dedup_hash


def _tools(root: Path) -> tuple[dict, str]:
    _write_profile(root)
    job_id = _seed_jobs(root)
    return build_tools(_config(root)), job_id


def _call(tools: dict, name: str, arguments: dict) -> dict:
    reply = handle(
        tools,
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
        server_name="jobsearchos",
        server_version="0.1.0",
    )
    assert reply is not None
    result = reply["result"]
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


def test_tools_list_matches_spec(tmp_path: Path) -> None:
    tools, _ = _tools(tmp_path)
    reply = handle(
        tools,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        server_name="jobsearchos",
        server_version="0.1.0",
    )
    assert reply is not None
    names = [tool["name"] for tool in reply["result"]["tools"]]
    assert len(EXPECTED) == 29
    assert len(names) == len(set(names)) == len(EXPECTED)
    assert set(names) == EXPECTED


def test_trawl_group(tmp_path: Path) -> None:
    tools, job_id = _tools(tmp_path)
    found = _call(tools, "trawl_search", {"q": "Python"})
    assert found["total"] == 1
    assert found["items"][0]["id"] == job_id
    detail = _call(tools, "trawl_get", {"job_id": job_id})
    assert detail["job"]["title"] == "Python Engineer"
    diff = _call(tools, "trawl_new", {})
    assert [item["id"] for item in diff["new"]] == [job_id]
    health = _call(tools, "trawl_health", {})
    assert "sources" in health
    task = _call(tools, "trawl_run", {})
    assert task["task"]["kind"] == "trawl_run"


def test_match_group(tmp_path: Path) -> None:
    tools, _ = _tools(tmp_path)
    found = _call(tools, "match_shortlist", {})
    assert found == {"total": 0, "items": []}


def test_hunt_group(tmp_path: Path) -> None:
    tools, _ = _tools(tmp_path)
    found = _call(tools, "hunt_pipeline", {})
    assert found["items"] == []
    assert found["counts"]["draft"] == 0


def test_os_group(tmp_path: Path) -> None:
    tools, job_id = _tools(tmp_path)
    today = _call(tools, "os_today", {})
    assert today["due"] == []
    assert today["tasks"]["queued"] == 0
    found = _call(tools, "os_search", {"q": "Python"})
    assert found["jobs"]
    entries = _call(tools, "os_timeline", {"job_id": job_id})
    assert entries["items"]
    task = _call(tools, "trawl_run", {})
    found_task = _call(tools, "os_task", {"task_id": task["task"]["id"]})
    assert found_task["kind"] == "trawl_run"
    profile = _call(tools, "os_profile", {})
    assert "resume_md" not in profile
    assert "about_md" in profile
    full = _call(tools, "os_profile", {"include_resume": True})
    assert full["resume_md"].startswith("# Resume")


def test_company_facts(tmp_path: Path) -> None:
    tools, _ = _tools(tmp_path)
    assert _call(tools, "os_company_queue", {})["items"] == [{"name": "Acme", "open_jobs": 1}]
    unsourced = handle(
        tools,
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "os_company_save", "arguments": {"name": "Acme", "hq": "Berlin", "sources": {}}},
        },
        server_name="jobsearchos",
        server_version="0.1.0",
    )
    assert unsourced is not None and unsourced["result"]["isError"]
    saved = _call(
        tools,
        "os_company_save",
        {"name": " ACME ", "hq": "Berlin", "sources": {"hq": "https://acme.example/about"}},
    )
    assert saved["sources"] == {"hq": "https://acme.example/about"}
    assert _call(tools, "os_company_get", {"name": "Acme"})["info"]["hq"] == "Berlin"
    assert _call(tools, "os_company_queue", {})["items"] == []


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (400, 200), "red").save(out, "PNG")
    return out.getvalue()


def test_fetch_logos_stores_thumbnail_once(tmp_path: Path, monkeypatch) -> None:
    _write_profile(tmp_path)
    _seed_jobs(tmp_path)
    monkeypatch.setattr(logos, "_is_public", lambda url: True)
    posting = {"@type": "JobPosting", "hiringOrganization": {"name": "Acme", "logo": "/logo.png"}}
    asked: list[str] = []

    def reply(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        if request.url.path == "/logo.png":
            return httpx.Response(200, content=_png())
        return httpx.Response(200, text=f'<script type="application/ld+json">{json.dumps(posting)}</script>')

    ctx = open_ctx(_config(tmp_path), actor="you")
    client = httpx.Client(transport=httpx.MockTransport(reply))
    try:
        assert logos.fetch_logos(ctx, client=client, pause=0) == {"saved": 1, "missing": 0, "retry_later": 0}
        stored = Image.open(io.BytesIO(logos.logo(ctx, " ACME ")))
        assert (stored.format, stored.size) == ("WEBP", (64, 32))
        assert logos.fetch_logos(ctx, client=client, pause=0)["saved"] == 0
        assert asked == ["/a1", "/logo.png"]
    finally:
        ctx.conn.close()


def test_private_addresses_are_not_fetched() -> None:
    assert not logos._is_public("http://127.0.0.1:8790/api/today")
    assert not logos._is_public("http://192.168.1.1/logo.png")
    assert not logos._is_public("file:///etc/passwd")


def test_pale_logo_gets_a_dark_background() -> None:
    out = io.BytesIO()
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    image.paste((230, 230, 230, 255), (16, 16, 48, 48))
    image.save(out, "PNG")
    stored = Image.open(io.BytesIO(logos._thumbnail(out.getvalue()))).convert("L")
    assert stored.getpixel((0, 0)) < 60 < 190 < stored.getpixel((32, 32))
