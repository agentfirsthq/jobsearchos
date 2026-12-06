"""Telegram notifications for shortlist events."""

from __future__ import annotations

import logging
import os

import httpx

log = logging.getLogger(__name__)

_TIMEOUT = 10.0
_logged: set[str] = set()


def telegram_configured() -> bool:
    return bool(os.getenv("TELEGRAM_BOT_TOKEN")) and bool(os.getenv("TELEGRAM_CHAT_ID"))


def send_telegram(text: str) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        _log_once("unconfigured", "telegram is not configured")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "Markdown",
        "disable_web_page_preview": True,
    }
    try:
        response = httpx.post(url, json=payload, timeout=_TIMEOUT)
    except httpx.HTTPError as exc:
        _log_once("failed", f"telegram request failed: {exc}")
        return False

    if response.status_code >= 400:
        _log_once("failed", f"telegram returned HTTP {response.status_code}")
        return False
    return True


def _log_once(key: str, message: str) -> None:
    if key in _logged:
        return
    _logged.add(key)
    log.warning(message)
