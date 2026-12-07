"""Company logos read from the company's own job postings, stored as small WebP thumbnails."""

from __future__ import annotations

import io
import ipaddress
import json
import re
import socket
import time
from collections.abc import Callable, Iterator
from html import unescape
from urllib.parse import urljoin, urlsplit

import httpx
from jso_core import db
from jso_core.clock import now
from PIL import Image

from jobsearchos.adapters import trawl

SIZE = 64
PAGES_PER_COMPANY = 3
_MAX_BYTES = 3_000_000
_MAX_PIXELS = 25_000_000
_FORMATS = ("PNG", "JPEG", "WEBP", "GIF", "ICO")
# Hosted career pages publish the company's own logo as og:image; job boards publish a share card there.
_OG_LOGO_HOSTS = ("greenhouse.io", "lever.co", "ashbyhq.com", "smartrecruiters.com", "myworkdayjobs.com")
_JSON_LD = re.compile(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", re.S | re.I)
_META = re.compile(r"<meta\b[^>]*>", re.I)
_ATTR = re.compile(r"""([\w:-]+)\s*=\s*("[^"]*"|'[^']*')""")


class Busy(Exception):
    """The site asked to slow down or is failing; try this company again on a later run."""


def logo(ctx, name: str) -> bytes | None:
    found = db.row(ctx.conn.execute("SELECT data FROM company_logos WHERE key = ?", (_key(name),)))
    return found["data"] if found else None


def fetch_logos(
    ctx,
    *,
    limit: int | None = None,
    client: httpx.Client | None = None,
    pause: float = 1.0,
    progress: Callable[[str], None] = lambda line: None,
) -> dict:
    """Fetch logos for companies not tried yet. A stored empty row means there is none to find."""
    pending = _pending(ctx)[:limit]
    saved = missing = later = 0
    own = client is None
    client = client or httpx.Client(timeout=15, headers={"User-Agent": "Mozilla/5.0 (compatible; JobSearchOS)"})
    try:
        for number, (key, urls) in enumerate(pending, 1):
            try:
                data, source = _find(client, urls)
            except Busy as exc:
                later += 1
                progress(f"{number}/{len(pending)} {key}: retry later ({exc})")
                continue
            finally:
                time.sleep(pause)
            ctx.conn.execute("INSERT OR REPLACE INTO company_logos VALUES (?, ?, ?, ?)", (key, data, source, now()))
            saved += data is not None
            missing += data is None
            progress(f"{number}/{len(pending)} {key}: {source or 'no logo'}")
    finally:
        if own:
            client.close()
    return {"saved": saved, "missing": missing, "retry_later": later}


def _pending(ctx) -> list[tuple[str, list[str]]]:
    if not trawl.tables_exist(ctx.conn):
        return []
    tried = {found["key"] for found in db.rows(ctx.conn.execute("SELECT key FROM company_logos"))}
    urls: dict[str, list[str]] = {}
    for found in db.rows(
        ctx.conn.execute(
            """
            SELECT company, url FROM jobs
            WHERE company IS NOT NULL AND trim(company) <> '' AND url IS NOT NULL
            ORDER BY closed_at IS NOT NULL, COALESCE(last_seen_at, scraped_at) DESC
            """
        )
    ):
        urls.setdefault(_key(found["company"]), []).append(found["url"])
    # Companies with the most postings are the ones seen most often in the lists.
    ordered = sorted(urls.items(), key=lambda item: -len(item[1]))
    return [(key, _spread(found)) for key, found in ordered if key not in tried]


def _spread(urls: list[str]) -> list[str]:
    """Prefer different hosts: one job board without logos should not use up every attempt."""
    first: dict[str, str] = {}
    for url in urls:
        first.setdefault(urlsplit(url).hostname or "", url)
    rest = [url for url in urls if url not in first.values()]
    return [*first.values(), *rest][:PAGES_PER_COMPANY]


def _find(client: httpx.Client, urls: list[str]) -> tuple[bytes | None, str | None]:
    busy: Busy | None = None
    for url in urls:
        try:
            page = _get(client, url)
            if page is None:
                continue
            for candidate in _candidates(page.decode("utf-8", "replace"), url):
                image = _get(client, candidate)
                data = _thumbnail(image) if image else None
                if data:
                    return data, candidate
        except Busy as exc:
            busy = exc
    if busy:
        raise busy
    return None, None


def _get(client: httpx.Client, url: str) -> bytes | None:
    """GET a public http(s) URL, checking every redirect hop; the URLs come from third-party pages."""
    try:
        for _ in range(5):
            if not _is_public(url):
                return None
            with client.stream("GET", url, follow_redirects=False) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers.get("location", ""))
                    continue
                if response.status_code == 429 or response.status_code >= 500:
                    raise Busy(f"HTTP {response.status_code} from {urlsplit(url).hostname}")
                if response.status_code != 200:
                    return None
                body = bytearray()
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > _MAX_BYTES:
                        return None
                return bytes(body)
    except httpx.TransportError as exc:
        raise Busy(type(exc).__name__) from exc
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        return None
    return None


def _is_public(url: str) -> bool:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        found = socket.getaddrinfo(parts.hostname, None)
    except (OSError, UnicodeError):
        return False
    return all(ipaddress.ip_address(entry[4][0]).is_global for entry in found)


def _candidates(page: str, url: str) -> Iterator[str]:
    for block in _JSON_LD.findall(page):
        try:
            data = json.loads(block, strict=False)
        except ValueError:
            continue
        for value in _organization_logos(data):
            if "cdn.bulldogjob.com" in value and "/square/" in value:
                # The square variant crops wide logos.
                yield value.replace("/square/", "/original/")
            yield urljoin(url, value)
    host = urlsplit(url).hostname or ""
    if any(host == known or host.endswith(f".{known}") for known in _OG_LOGO_HOSTS):
        for tag in _META.findall(page):
            attrs = {name.lower(): unescape(value[1:-1]) for name, value in _ATTR.findall(tag)}
            if attrs.get("property") == "og:image" and attrs.get("content"):
                yield urljoin(url, attrs["content"])


def _organization_logos(node: object) -> Iterator[str]:
    if isinstance(node, list):
        for item in node:
            yield from _organization_logos(item)
    elif isinstance(node, dict):
        organization = node.get("hiringOrganization")
        if isinstance(organization, dict):
            value = organization.get("logo")
            if isinstance(value, dict):
                value = value.get("url")
            if isinstance(value, str) and value.strip():
                yield value.strip()
        yield from _organization_logos(node.get("@graph") or [])


def _thumbnail(data: bytes) -> bytes | None:
    try:
        with Image.open(io.BytesIO(data), formats=_FORMATS) as image:
            if image.width * image.height > _MAX_PIXELS or min(image.size) < 16:
                return None
            small = image.convert("RGBA")
        small.thumbnail((SIZE, SIZE))
        # A very wide wordmark shrinks to an unreadable stripe in a square tile; the initial reads better.
        if small.width > 5 * small.height:
            return None
        # A pale logo drawn for dark pages disappears on the white tile the UI puts behind it.
        if Image.alpha_composite(Image.new("RGBA", small.size, "white"), small).convert("L").getextrema()[0] > 190:
            small = Image.alpha_composite(Image.new("RGBA", small.size, "#222"), small)
        out = io.BytesIO()
        small.save(out, "WEBP", quality=80)
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    return out.getvalue()


def _key(company: str) -> str:
    return company.casefold().strip()
