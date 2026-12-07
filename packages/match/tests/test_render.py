from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from jso_core.profile import Contact
from jso_match import render
from jso_match.render import md_to_typst


@pytest.mark.parametrize(
    ("md", "expected"),
    [
        ("# Jane Doe", "#name[Jane Doe]"),
        ("## Summary", "#section[Summary]"),
        ("### Senior Engineer, Acme, 2022-2024", "#entry[Senior Engineer, Acme, 2022-2024]"),
        ("- one item", "- one item"),
        ("* one item", "- one item"),
        ("**strong**", "*strong*"),
        ("*emphasis*", "_emphasis_"),
        ("_emphasis_", "_emphasis_"),
        ("[text](https://example.test/a)", '#link("https://example.test/a")[text]'),
        ("first\n\nsecond", "first\n\nsecond"),
    ],
)
def test_md_to_typst_golden(md: str, expected: str) -> None:
    assert md_to_typst(md) == expected


def test_md_to_typst_escapes_specials() -> None:
    assert md_to_typst("C# and $5") == "C\\# and \\$5"
    assert md_to_typst("a_b @c <d> [e] ~f") == "a\\_b \\@c \\<d\\> \\[e\\] \\~f"


def test_md_to_typst_escapes_markdown_punctuation_inside_headings() -> None:
    assert md_to_typst("# C# Engineer") == "#name[C\\# Engineer]"


def test_render_pdf_returns_none_without_typst(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(render, "typst_available", lambda: False)

    assert render.render_pdf("# Jane Doe", tmp_path / "out.pdf", kind="resume", contact=Contact()) is None


def test_resume_headline_stays_above_contacts() -> None:
    body = render._document_body(
        "#name[Jane Doe]\n\nBackend Engineer\n\n#section[Summary]",
        "resume",
        Contact(email="jane@example.test"),
    )

    assert body == "#name[Jane Doe]\n\n#headline[Backend Engineer]\n\n#box[jane\\@example.test]\n\n#section[Summary]"


@pytest.mark.skipif(not render.typst_available(), reason="typst is not installed")
def test_render_pdf_text_layer_keeps_reading_order(tmp_path: Path) -> None:
    pdftotext = shutil.which("pdftotext")
    if pdftotext is None:
        pytest.skip("pdftotext is not installed")
    md = (Path(__file__).parents[3] / "config" / "resume.example.md").read_text(encoding="utf-8")
    out = render.render_pdf(md, tmp_path / "resume.pdf", kind="resume", contact=Contact(email="ada@example.test"))
    assert out is not None

    text = subprocess.run([pdftotext, str(out), "-"], capture_output=True, text=True, check=True).stdout
    order = [
        "Ada Nordmann",
        "Senior Backend Engineer",
        "ada@example.test",
        "SUMMARY",
        "SKILLS",
        "EXPERIENCE",
        "EDUCATION",
        "LANGUAGES",
    ]
    positions = [text.index(item) for item in order]
    assert positions == sorted(positions)
    assert "ﬁ" not in text and "Kubernetes" in text and "Amazon Web Services" in text


@pytest.mark.skipif(not render.typst_available(), reason="typst is not installed")
def test_render_pdf_compiles(tmp_path: Path) -> None:
    out = tmp_path / "resume.pdf"
    result = render.render_pdf(
        "# Jane Doe\n\n## Summary\n\nBackend engineer.",
        out,
        kind="resume",
        contact=Contact(email="jane@example.test"),
    )

    assert result == out
    assert out.exists()
    assert out.stat().st_size > 0
