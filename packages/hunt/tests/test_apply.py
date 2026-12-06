import functools
import http.server
import importlib.util
import shutil
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from jso_core.errors import InvalidInput, JsoError
from jso_core.profile import Contact
from jso_hunt.apply import FillResult, _form_url, ashby, detect, greenhouse, lever, prepare, workable

HAS_PLAYWRIGHT = importlib.util.find_spec("playwright") is not None
FIXTURES = Path(__file__).parent / "fixtures"
FIELD_KEYS = {
    "name",
    "first_name",
    "last_name",
    "email",
    "phone",
    "location",
    "linkedin",
    "github",
    "website",
    "resume",
    "cover_letter",
}


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://boards.greenhouse.io/acme/jobs/123", "greenhouse"),
        ("https://job-boards.greenhouse.io/acme/jobs/123", "greenhouse"),
        ("https://acme.greenhouse.io/embed/job_app?for=acme", "greenhouse"),
        ("https://jobs.lever.co/acme/123", "lever"),
        ("https://jobs.ashbyhq.com/acme/123", "ashby"),
        ("https://apply.workable.com/acme/j/ABC123", "workable"),
        ("https://acme.workable.com/j/ABC123", "workable"),
        ("https://example.com/apply", None),
        ("https://greenhouse.io/acme/jobs/123", None),
        ("https://lever.co/acme/123", None),
        ("not a url", None),
    ],
)
def test_detect(url: str, expected: str | None) -> None:
    assert detect(url) == expected


@pytest.mark.parametrize("module", [greenhouse, lever, ashby, workable])
def test_fields_cover_every_key(module: Any) -> None:
    assert set(module.FIELDS) == FIELD_KEYS
    assert module.CONFIRMATION


@pytest.mark.parametrize(
    ("url", "form_path", "expected"),
    [
        ("https://jobs.lever.co/acme/123", "/apply", "https://jobs.lever.co/acme/123/apply"),
        ("https://jobs.lever.co/acme/123/apply", "/apply", "https://jobs.lever.co/acme/123/apply"),
        (
            "https://jobs.ashbyhq.com/acme/123/?src=x",
            "/application",
            "https://jobs.ashbyhq.com/acme/123/application?src=x",
        ),
        ("https://boards.greenhouse.io/acme/jobs/1", "", "https://boards.greenhouse.io/acme/jobs/1"),
    ],
)
def test_form_url(url: str, form_path: str, expected: str) -> None:
    assert _form_url(url, form_path) == expected


def test_fill_result_shape() -> None:
    result = FillResult(ats="lever", filled=("email",), missing=(), submitted=False)
    assert result.ats == "lever"
    assert result.filled == ("email",)
    assert result.missing == ()
    assert result.submitted is False


def test_prepare_rejects_unsupported_ats() -> None:
    with pytest.raises(InvalidInput, match="unsupported ATS"):
        prepare(
            "https://example.com/apply",
            Contact(name="Ada Lovelace"),
            resume_pdf=None,
            cover_letter_pdf=None,
            cover_letter_text=None,
        )


def test_prepare_without_playwright(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "playwright", None)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    with pytest.raises(JsoError, match="install jso-hunt"):
        prepare(
            "https://jobs.lever.co/acme/123",
            Contact(name="Ada Lovelace"),
            resume_pdf=None,
            cover_letter_pdf=None,
            cover_letter_text=None,
        )


def _serve(directory: Path) -> http.server.ThreadingHTTPServer:
    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(directory)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.mark.skipif(not HAS_PLAYWRIGHT, reason="playwright is not installed")
def test_prepare_fills_greenhouse_form(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    site = tmp_path / "site"
    site.mkdir()
    shutil.copy(FIXTURES / "greenhouse.html", site / "apply.html")
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4\n%%EOF\n")
    server = _serve(site)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("jso_hunt.apply.detect", lambda url: "greenhouse")
    try:
        port = int(server.server_address[1])
        result = prepare(
            f"http://127.0.0.1:{port}/apply.html",
            Contact(
                name="Ada Lovelace",
                email="ada@example.com",
                phone="+1 555 0100",
                location="London",
                linkedin="https://linkedin.com/in/ada",
                github="https://github.com/ada",
                website="https://ada.dev",
            ),
            resume_pdf=resume,
            cover_letter_pdf=None,
            cover_letter_text="Dear team,",
        )
    finally:
        server.shutdown()
        server.server_close()

    assert result.ats == "greenhouse"
    assert result.submitted is True
    assert set(result.filled) == FIELD_KEYS - {"name"}
    assert result.missing == ()
