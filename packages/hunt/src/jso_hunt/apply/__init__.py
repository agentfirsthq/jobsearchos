"""Autofill helpers for the supported ATS apply forms."""

import contextlib
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import urlparse

from jso_core.errors import InvalidInput, JsoError
from jso_core.profile import Contact

from jso_hunt.apply.ashby import CONFIRMATION as ASHBY_CONFIRMATION
from jso_hunt.apply.ashby import FIELDS as ASHBY_FIELDS
from jso_hunt.apply.greenhouse import CONFIRMATION as GREENHOUSE_CONFIRMATION
from jso_hunt.apply.greenhouse import FIELDS as GREENHOUSE_FIELDS
from jso_hunt.apply.lever import CONFIRMATION as LEVER_CONFIRMATION
from jso_hunt.apply.lever import FIELDS as LEVER_FIELDS
from jso_hunt.apply.workable import CONFIRMATION as WORKABLE_CONFIRMATION
from jso_hunt.apply.workable import FIELDS as WORKABLE_FIELDS

Ats = Literal["greenhouse", "lever", "ashby", "workable"]

_POLL_MS = 250
_PROFILE_DIR = Path("data/browser")
_MISSING_PLAYWRIGHT = "install jso-hunt[apply] and run: playwright install chromium"


@dataclass(frozen=True, slots=True)
class FillResult:
    ats: Ats | None
    filled: tuple[str, ...]
    missing: tuple[str, ...]
    submitted: bool


@dataclass(frozen=True, slots=True)
class _Spec:
    fields: dict[str, list[str]]
    confirmation: list[str]
    # Lever, Ashby and Workable postings show the description; the form lives under this path.
    form_path: str = ""


_SPECS: dict[str, _Spec] = {
    "greenhouse": _Spec(GREENHOUSE_FIELDS, GREENHOUSE_CONFIRMATION),
    "lever": _Spec(LEVER_FIELDS, LEVER_CONFIRMATION, "/apply"),
    "ashby": _Spec(ASHBY_FIELDS, ASHBY_CONFIRMATION, "/application"),
    "workable": _Spec(WORKABLE_FIELDS, WORKABLE_CONFIRMATION, "/apply"),
}

_GREENHOUSE_HOSTS = frozenset({"boards.greenhouse.io", "job-boards.greenhouse.io"})


def detect(url: str) -> str | None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    if not host:
        return None
    if host in _GREENHOUSE_HOSTS or (host.endswith(".greenhouse.io") and path.startswith("/embed")):
        return "greenhouse"
    if host == "jobs.lever.co":
        return "lever"
    if host == "jobs.ashbyhq.com":
        return "ashby"
    if host == "apply.workable.com" or (host.endswith(".workable.com") and path.startswith("/j/")):
        return "workable"
    return None


def prepare(
    url: str,
    contact: Contact,
    *,
    resume_pdf: Path | None,
    cover_letter_pdf: Path | None,
    cover_letter_text: str | None,
    timeout_min: int = 30,
) -> FillResult:
    ats = detect(url)
    if ats is None:
        raise InvalidInput("unsupported ATS")
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise JsoError(_MISSING_PLAYWRIGHT) from exc

    spec = _SPECS[ats]
    values = _values(contact, resume_pdf, cover_letter_pdf, cover_letter_text)
    _PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_min * 60
    filled: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    submitted = False

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(str(_PROFILE_DIR), headless=False)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            try:
                page.goto(_form_url(url, spec.form_path))
            except PlaywrightError as exc:
                raise JsoError(f"could not open {url}: {exc}") from exc
            filled = _fill(page, spec.fields, values)
            missing = _missing(page, spec.fields)
            while time.monotonic() < deadline and not page.is_closed():
                # The person may close the window at any moment; Playwright then raises on the closed page.
                try:
                    if _confirmed(page, spec.confirmation):
                        submitted = True
                        break
                    page.wait_for_timeout(_POLL_MS)
                except PlaywrightError:
                    break
        finally:
            with contextlib.suppress(Exception):
                context.close()

    return FillResult(cast("Ats", ats), filled, missing, submitted)


def _form_url(url: str, form_path: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.rstrip("/")
    if not form_path or path.endswith(form_path):
        return url
    return parsed._replace(path=path + form_path).geturl()


def _values(
    contact: Contact,
    resume_pdf: Path | None,
    cover_letter_pdf: Path | None,
    cover_letter_text: str | None,
) -> dict[str, str | Path]:
    first, _, last = contact.name.strip().partition(" ")
    values: dict[str, str | Path] = {}
    for key, value in (
        ("name", contact.name.strip()),
        ("first_name", first),
        ("last_name", last),
        ("email", contact.email),
        ("phone", contact.phone),
        ("location", contact.location),
        ("linkedin", contact.linkedin),
        ("github", contact.github),
        ("website", contact.website),
    ):
        if value:
            values[key] = value
    if resume_pdf is not None:
        values["resume"] = resume_pdf
    if cover_letter_pdf is not None:
        values["cover_letter"] = cover_letter_pdf
    elif cover_letter_text:
        values["cover_letter"] = cover_letter_text
    return values


def _element(page: Any, selectors: list[str]) -> Any | None:
    for selector in selectors:
        locator = page.locator(selector)
        if locator.count():
            return locator.first
    return None


def _fill(page: Any, fields: dict[str, list[str]], values: dict[str, str | Path]) -> tuple[str, ...]:
    filled: list[str] = []
    for key, selectors in fields.items():
        value = values.get(key)
        if value is None:
            continue
        for selector in selectors:
            locator = page.locator(selector)
            if not locator.count():
                continue
            target = locator.first
            is_file = target.get_attribute("type") == "file"
            if isinstance(value, Path):
                if not is_file:
                    continue
                target.set_input_files(str(value))
            else:
                if is_file:
                    continue
                target.fill(value)
            filled.append(key)
            break
    return tuple(filled)


def _missing(page: Any, fields: dict[str, list[str]]) -> tuple[str, ...]:
    missing: list[str] = []
    for key, selectors in fields.items():
        locator = _element(page, selectors)
        if locator is None or not _is_required(locator):
            continue
        if locator.get_attribute("type") == "file":
            empty = bool(locator.evaluate("element => element.files.length === 0"))
        else:
            empty = not (locator.input_value() or "").strip()
        if empty:
            missing.append(key)
    return tuple(missing)


def _is_required(locator: Any) -> bool:
    if locator.get_attribute("required") is not None:
        return True
    return (locator.get_attribute("aria-required") or "").lower() == "true"


def _confirmed(page: Any, markers: list[str]) -> bool:
    texts = (page.url, page.inner_text("body"))
    return any(marker.lower() in text.lower() for text in texts for marker in markers)
