"""Tests for the HTTP API and static web build."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import pytest
from jobsearchos import server, services
from jobsearchos.bootstrap import open_ctx
from jobsearchos.config import Config, DigestCfg, HuntCfg, MatchCfg, ServerCfg, TrawlCfg
from jobtrawl.models import NormalizedJob
from jobtrawl.store import Store

MASTER = """# Jane Doe

## Summary

Backend engineer with 8 years of experience.

## Experience

### Senior Engineer, Acme, 2022-2024

- Built Python services handling 4 million requests.
"""


class _StubLLM:
    model = "stub"
    exhausted = False

    def chat_json(self, system: str, user: str, *, max_tokens: int = 500, temperature: float = 0.1) -> dict:
        return {"score": 4, "summary": "good fit"}

    def chat_text(self, system: str, user: str, *, max_tokens: int = 2000, temperature: float = 0.3) -> str:
        if "counter-offer" in system:
            return "Thanks for the offer. I would like to discuss the base compensation."
        return MASTER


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
        server=ServerCfg("127.0.0.1", 0),
    )


def _write_profile(root: Path) -> None:
    config = root / "config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "profile.md").write_text("# About\n\nEngineer.\n", encoding="utf-8")
    (config / "resume.md").write_text(MASTER, encoding="utf-8")
    (config / "profile.yaml").write_text("filters:\n  roles: []\n", encoding="utf-8")


def _seed_jobs(root: Path, count: int) -> list[str]:
    jobs = [
        NormalizedJob(
            external_id=f"a{index}",
            source="ats",
            title=f"Python Engineer {index}",
            company="Acme",
            url=f"https://example.com/a{index}",
            description="Build backend services in Python.",
            location="Berlin",
            country="Germany",
        )
        for index in range(count)
    ]
    store = Store(str(root / "data" / "jobsearch.db"))
    try:
        run_id = store.start_run()
        store.upsert_many(jobs, run_id=run_id)
        store.finish_run(run_id, seen=len(jobs), new=len(jobs), gone=0)
    finally:
        store.close()
    return [job.dedup_hash for job in jobs]


def _write_web(root: Path) -> None:
    dist = root / "web" / "dist"
    (dist / "assets").mkdir(parents=True, exist_ok=True)
    (dist / "index.html").write_text("<!doctype html><title>spa</title>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('app')", encoding="utf-8")


def _call(
    base: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, str], Any]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        base + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        response = urllib.request.urlopen(request, timeout=10)
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        try:
            parsed: Any = json.loads(payload)
        except json.JSONDecodeError:
            parsed = payload
        return exc.code, dict(exc.headers), parsed
    payload = response.read()
    content_type = response.headers.get("Content-Type", "")
    parsed = json.loads(payload) if payload and "json" in content_type else payload
    return response.status, dict(response.headers), parsed


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cfg = _config(tmp_path)
    _write_profile(tmp_path)
    _write_web(tmp_path)
    job_ids = _seed_jobs(tmp_path, 3)

    setup_ctx = open_ctx(cfg)
    setup_ctx._llm = _StubLLM()
    document = services.tailor(setup_ctx, job_ids[0], "resume")
    setup_ctx.conn.close()

    real_open = server.open_ctx

    def fake_open(config: Config, *, actor: str = "you"):
        context = real_open(config, actor=actor)
        context._llm = _StubLLM()
        return context

    monkeypatch.setattr(server, "open_ctx", fake_open)
    httpd = server.create_server(cfg, "127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        yield SimpleNamespace(base=base, jobs=job_ids, document=document, cfg=cfg)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_meta_sources_stats_profile(api: SimpleNamespace) -> None:
    status, _, meta = _call(api.base, "GET", "/api/meta")
    assert status == 200
    assert set(meta) == {"version", "typst", "autofill", "llm_configured", "telegram", "trawl_ready"}
    assert isinstance(meta["trawl_ready"], bool)

    status, _, sources = _call(api.base, "GET", "/api/sources")
    assert status == 200
    assert isinstance(sources, dict)

    status, _, stats = _call(api.base, "GET", "/api/stats")
    assert status == 200
    assert "counts" in stats

    status, _, profile = _call(api.base, "GET", "/api/profile")
    assert status == 200
    assert profile["about_md"].startswith("# About")

    status, _, saved = _call(api.base, "PUT", "/api/profile", {"about_md": "# About\n\nUpdated.\n"})
    assert status == 200
    assert saved["about_md"].startswith("# About\n\nUpdated.")

    status, _, today = _call(api.base, "GET", "/api/today")
    assert status == 200
    assert {"due", "interviews", "new_shortlist", "closed_postings", "tasks", "counts"} <= set(today)

    status, _, search = _call(api.base, "GET", "/api/search?q=Python")
    assert status == 200
    assert set(search) == {"jobs", "applications", "contacts", "companies", "documents"}

    status, _, companies = _call(api.base, "GET", "/api/companies")
    assert status == 200
    assert any(item["name"] == "Acme" for item in companies["items"])


def test_jobs_evaluate_verdict_shortlist(api: SimpleNamespace) -> None:
    status, _, jobs = _call(api.base, "GET", "/api/jobs?limit=2")
    assert status == 200
    assert jobs["total"] == 3
    assert len(jobs["items"]) == 2

    job_id = api.jobs[0]
    status, _, detail = _call(api.base, "GET", f"/api/jobs/{quote(job_id)}")
    assert status == 200
    assert detail["job"]["id"] == job_id

    status, _, match = _call(api.base, "POST", f"/api/jobs/{quote(job_id)}/evaluate", {"force": True})
    assert status == 200
    assert match["score"] == 4

    status, _, updated = _call(api.base, "POST", "/api/verdict", {"job_ids": [api.jobs[1]], "verdict": "shortlist"})
    assert status == 200
    assert updated["updated"] == 1

    status, _, shortlist = _call(api.base, "GET", "/api/shortlist?verdict=shortlist")
    assert status == 200
    ids = {item["job_id"] for item in shortlist["items"]}
    assert {api.jobs[0], api.jobs[1]} <= ids

    status, _, queued = _call(api.base, "POST", "/api/shortlist/reevaluate", {"verdicts": ["shortlist"]})
    assert status == 200
    assert "queued" in queued

    status, _, tailored = _call(api.base, "POST", f"/api/jobs/{quote(api.jobs[2])}/tailor", {"kind": "resume"})
    assert status == 200
    assert tailored["task"]["kind"] == "tailor"


def test_documents(api: SimpleNamespace) -> None:
    document_id = api.document["id"]

    status, _, listed = _call(api.base, "GET", "/api/documents")
    assert status == 200
    assert listed["total"] >= 1
    assert "source_md" not in listed["items"][0]

    status, _, found = _call(api.base, "GET", f"/api/documents/{document_id}")
    assert status == 200
    assert found["id"] == document_id

    status, _, saved = _call(
        api.base,
        "PUT",
        f"/api/documents/{document_id}",
        {"source_md": MASTER + "\nEdited.\n"},
    )
    assert status == 200
    assert saved["version"] == api.document["version"] + 1

    status, headers, payload = _call(api.base, "GET", f"/api/documents/{api.document['id']}/pdf")
    if api.document["pdf_path"]:
        assert status == 200
        assert headers["Content-Type"] == "application/pdf"
    else:
        assert status == 404
        assert "error" in payload


def test_applications_flow(api: SimpleNamespace) -> None:
    status, _, application = _call(api.base, "POST", "/api/applications", {"job_id": api.jobs[0]})
    assert status == 200
    app_id = application["id"]

    status, _, detail = _call(api.base, "GET", f"/api/applications/{app_id}")
    assert status == 200
    assert detail["application"]["id"] == app_id

    status, _, patched = _call(
        api.base,
        "PATCH",
        f"/api/applications/{app_id}",
        {"status": "applied", "notes": "Waiting", "next_action": "Follow up"},
    )
    assert status == 200
    assert patched["status"] == "applied"
    assert patched["notes"] == "Waiting"

    status, _, entry = _call(
        api.base,
        "POST",
        f"/api/applications/{app_id}/log",
        {"type": "note", "text": "Spoke to the recruiter"},
    )
    assert status == 200
    assert entry["type"] == "note"

    status, _, prep = _call(api.base, "POST", f"/api/applications/{app_id}/prep", {"stage": "interview"})
    assert status == 200
    assert prep["task"]["kind"] == "prep"

    status, _, offer = _call(api.base, "PUT", f"/api/applications/{app_id}/offer", {"base": 90000, "currency": "eur"})
    assert status == 200
    assert offer["base"] == 90000

    status, _, counter = _call(api.base, "POST", f"/api/applications/{app_id}/counter", {"target": 100000})
    assert status == 200
    assert counter["text"]

    status, _, compared = _call(api.base, "GET", f"/api/offers/compare?ids={app_id}")
    assert status == 200
    assert compared[0]["application_id"] == app_id

    status, _, listed = _call(api.base, "GET", "/api/applications?status=all")
    assert status == 200
    assert listed["total"] == 1


def test_autofill_requires_loopback(api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    status, _, application = _call(api.base, "POST", "/api/applications", {"job_id": api.jobs[0]})
    assert status == 200
    monkeypatch.setattr(server, "_client_address", lambda: "203.0.113.9")
    status, _, payload = _call(api.base, "POST", f"/api/applications/{application['id']}/autofill", {})
    assert status == 403
    assert "error" in payload


def test_contacts(api: SimpleNamespace) -> None:
    status, _, application = _call(api.base, "POST", "/api/applications", {"job_id": api.jobs[0]})
    assert status == 200
    app_id = application["id"]

    status, _, contact = _call(
        api.base,
        "POST",
        "/api/contacts",
        {"name": "Ada Recruiter", "company": "Acme", "relation": "recruiter"},
    )
    assert status == 200
    contact_id = contact["id"]

    status, _, linked = _call(api.base, "POST", f"/api/applications/{app_id}/contacts/{contact_id}")
    assert status == 200

    status, _, found = _call(api.base, "GET", f"/api/contacts/{contact_id}")
    assert status == 200
    assert found["name"] == "Ada Recruiter"
    assert [item["id"] for item in found["applications"]] == [app_id]

    status, _, updated = _call(api.base, "PATCH", f"/api/contacts/{contact_id}", {"role": "Talent"})
    assert status == 200
    assert updated["role"] == "Talent"

    status, _, listed = _call(api.base, "GET", f"/api/contacts?application_id={app_id}")
    assert status == 200
    assert listed["total"] == 1

    status, _, deleted = _call(api.base, "DELETE", f"/api/contacts/{contact_id}")
    assert status == 200
    assert deleted == {"ok": True}

    status, _, _ = _call(api.base, "GET", f"/api/contacts/{contact_id}")
    assert status == 404


def test_views_tasks_and_timeline(api: SimpleNamespace) -> None:
    status, _, views = _call(api.base, "GET", "/api/views?object=jobs")
    assert status == 200
    assert isinstance(views, list)

    status, _, created = _call(
        api.base,
        "POST",
        "/api/views",
        {
            "object": "jobs",
            "name": "Mine",
            "config": {"mode": "table", "filters": {}, "sort": "new", "columns": []},
        },
    )
    assert status == 200
    view_id = created["id"]

    status, _, updated = _call(api.base, "PATCH", f"/api/views/{view_id}", {"position": 9})
    assert status == 200
    assert updated["position"] == 9

    status, _, deleted = _call(api.base, "DELETE", f"/api/views/{view_id}")
    assert status == 200
    assert deleted == {"ok": True}

    status, _, run = _call(api.base, "POST", "/api/trawl/run", {})
    assert status == 200
    task_id = run["task"]["id"]

    status, _, task = _call(api.base, "GET", f"/api/tasks/{task_id}")
    assert status == 200
    assert task["id"] == task_id

    status, _, task_list = _call(api.base, "GET", "/api/tasks?status=queued")
    assert status == 200
    assert any(item["id"] == task_id for item in task_list)

    status, _, entries = _call(api.base, "GET", f"/api/timeline?job_id={quote(api.jobs[0])}")
    assert status == 200
    assert isinstance(entries, list)


def test_spa_fallback_and_asset_cache(api: SimpleNamespace) -> None:
    status, headers, payload = _call(api.base, "GET", "/pipeline")
    assert status == 200
    assert b"spa" in payload
    assert headers["Cache-Control"] == "no-cache"

    status, headers, payload = _call(api.base, "GET", "/assets/app.js")
    assert status == 200
    assert payload == b"console.log('app')"
    assert headers["Cache-Control"] == "public, max-age=31536000, immutable"


def test_error_statuses(api: SimpleNamespace) -> None:
    status, _, payload = _call(api.base, "GET", "/api/applications/99999")
    assert status == 404
    assert "error" in payload

    status, _, payload = _call(api.base, "GET", "/api/jobs?limit=abc")
    assert status == 400
    assert "error" in payload

    status, _, first = _call(api.base, "POST", "/api/applications", {"job_id": api.jobs[0]})
    assert status == 200
    status, _, payload = _call(api.base, "POST", "/api/applications", {"job_id": api.jobs[0]})
    assert status == 409
    assert "error" in payload

    status, _, payload = _call(api.base, "GET", f"/api/tasks/{first['id'] + 9999}")
    assert status == 404
    assert "error" in payload


def test_view_sort_bad_position_and_pdf_outside_docs(api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    status, _, created = _call(
        api.base,
        "POST",
        "/api/views",
        {"object": "jobs", "name": "Top", "config": {"mode": "table", "filters": {}, "sort": "score", "columns": []}},
    )
    assert status == 200
    seen: dict[str, Any] = {}
    real_search = services.trawl.search

    def spy(conn, **filters):
        seen.update(filters)
        return real_search(conn, **filters)

    monkeypatch.setattr(services.trawl, "search", spy)
    status, _, _ = _call(api.base, "GET", f"/api/jobs?view={created['id']}")
    assert status == 200
    assert seen["sort"] == "score"

    status, _, payload = _call(api.base, "PATCH", f"/api/views/{created['id']}", {"position": "top"})
    assert status == 400
    assert "error" in payload

    (api.cfg.docs_dir.parent / "secret.pdf").write_bytes(b"%PDF secret")
    context = open_ctx(api.cfg)
    with context.conn:
        context.conn.execute("UPDATE documents SET pdf_path = ? WHERE id = ?", ("../secret.pdf", api.document["id"]))
    context.conn.close()
    status, _, _ = _call(api.base, "GET", f"/api/documents/{api.document['id']}/pdf")
    assert status == 404


def test_settings_save_applies_without_restart_and_rejects_bad_values(api: SimpleNamespace) -> None:
    status, _, before = _call(api.base, "GET", "/api/settings")
    assert status == 200
    assert before["values"]["hunt"]["follow_up_days"] == 7
    assert "api_key" not in json.dumps(before["llm"]).lower()

    status, _, after = _call(api.base, "PUT", "/api/settings", {"hunt": {"follow_up_days": 10}})
    assert status == 200
    assert after["values"]["hunt"]["follow_up_days"] == 10
    status, _, again = _call(api.base, "GET", "/api/settings")
    assert again["values"]["hunt"]["follow_up_days"] == 10

    status, _, _ = _call(api.base, "PUT", "/api/settings", {"digest": {"hour_utc": 24}})
    assert status == 400
    status, _, _ = _call(api.base, "PUT", "/api/settings", {"server": {"port": 1}})
    assert status == 400
