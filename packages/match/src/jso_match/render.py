"""Render tailored Markdown to PDF through Typst."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import tempfile
from dataclasses import fields
from pathlib import Path
from typing import Literal

from jso_core.errors import JsoError
from jso_core.profile import Contact

log = logging.getLogger(__name__)

Kind = Literal["resume", "cover_letter"]

TEMPLATE_PATH = Path(__file__).parent / "templates" / "resume.typ"
TIMEOUT_SECONDS = 30
SPECIALS = frozenset("\\#$@<>*_`[]~")

_HEADING_RE = re.compile(r"^(#{1,3})\s+(.*)$")
_BULLET_RE = re.compile(r"^[-*]\s+(.*)$")
_INLINE_RE = re.compile(r"\*\*(.+?)\*\*|\*(.+?)\*|_(.+?)_|\[([^\]]*)\]\(([^)]*)\)")

_HEADING_FUNCTIONS = {1: "name", 2: "section", 3: "entry"}
_warned_missing = False


def typst_available() -> bool:
    return shutil.which("typst") is not None


def md_to_typst(md: str) -> str:
    lines = md.replace("\r\n", "\n").split("\n")
    rendered = [_render_line(line) for line in lines]
    return "\n".join(rendered)


def render_pdf(md: str, out_pdf: Path, *, kind: Kind, contact: Contact) -> Path | None:
    global _warned_missing
    if not typst_available():
        if not _warned_missing:
            log.warning("typst is not installed; writing Markdown only")
            _warned_missing = True
        return None

    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    main = template.replace("__BODY__", _document_body(md_to_typst(md), kind, contact))

    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        (workdir / "resume.typ").write_text(template, encoding="utf-8")
        (workdir / "main.typ").write_text(main, encoding="utf-8")
        try:
            result = subprocess.run(
                ["typst", "compile", "main.typ", "out.pdf"],
                cwd=workdir,
                capture_output=True,
                text=True,
                timeout=TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise JsoError("typst compile timed out") from exc
        if result.returncode != 0:
            raise JsoError(f"typst compile failed: {result.stderr[:500]}")
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(workdir / "out.pdf"), str(out_pdf))
    return out_pdf


def _render_line(line: str) -> str:
    stripped = line.strip()
    if not stripped:
        return ""
    heading = _HEADING_RE.match(stripped)
    if heading is not None:
        function = _HEADING_FUNCTIONS[len(heading.group(1))]
        return f"#{function}[{_inline(heading.group(2))}]"
    bullet = _BULLET_RE.match(stripped)
    if bullet is not None:
        return f"- {_inline(bullet.group(1))}"
    return _inline(stripped)


def _inline(text: str) -> str:
    out: list[str] = []
    position = 0
    for match in _INLINE_RE.finditer(text):
        out.append(_escape(text[position : match.start()]))
        bold, italic_star, italic_underscore, label, url = match.groups()
        if bold is not None:
            out.append(f"*{_escape(bold)}*")
        elif italic_star is not None:
            out.append(f"_{_escape(italic_star)}_")
        elif italic_underscore is not None:
            out.append(f"_{_escape(italic_underscore)}_")
        else:
            out.append(f'#link("{_escape_string(url)}")[{_escape(label)}]')
        position = match.end()
    out.append(_escape(text[position:]))
    return "".join(out)


def _escape(text: str) -> str:
    return "".join(f"\\{char}" if char in SPECIALS else char for char in text)


def _escape_string(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _contact_line(contact: Contact) -> str:
    parts: list[str] = []
    for field in fields(contact):
        if field.name == "name":
            continue
        value = getattr(contact, field.name)
        if value:
            # box keeps each item on one line, so a URL never splits across lines.
            parts.append(f"#box[{_escape(value)}]")
    return " · ".join(parts)


def _document_body(body: str, kind: Kind, contact: Contact) -> str:
    line = _contact_line(contact)
    if kind != "resume" or not body.startswith("#name["):
        return f"{line}\n\n{body}" if line else body
    first, _, rest = body.partition("\n")
    rest = rest.lstrip("\n")
    head = [first]
    # A plain line right after the name is the target-role headline; it stays above the contacts.
    next_line, _, after = rest.partition("\n")
    if next_line and not next_line.startswith(("#", "- ")):
        head.append(f"#headline[{next_line}]")
        rest = after.lstrip("\n")
    if line:
        head.append(line)
    return "\n\n".join([*head, rest])
