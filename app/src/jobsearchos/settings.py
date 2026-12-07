"""Read and edit the tunable part of config.yaml for the Settings page.

Edits rewrite only the changed `key: value` lines, so comments and layout in the
user's file survive. Secrets stay in the environment and are reported as set or not.
"""

from __future__ import annotations

import os
import re
import sqlite3
import tempfile
from collections.abc import Callable
from contextlib import closing, suppress
from pathlib import Path
from typing import Any

import yaml
from jso_core.errors import InvalidInput
from jso_core.llm import DEFAULT_BASE, DEFAULT_MODEL, llm_configured

from jobsearchos.config import Config, config_path, load_config
from jobsearchos.notify import telegram_configured

# (section, key) -> (type, min, max). Only these keys are editable from the UI.
FIELDS: dict[tuple[str, str], tuple[type, float | None, float | None]] = {
    ("trawl", "every_hours"): (float, 1, 168),
    ("trawl", "heuristic_score"): (bool, None, None),
    ("match", "prefilter_min"): (int, 0, 100),
    ("match", "per_run"): (int, 0, 1000),
    ("match", "auto_evaluate"): (bool, None, None),
    ("hunt", "follow_up_days"): (int, 1, 90),
    ("hunt", "ghost_after_days"): (int, 1, 365),
    ("hunt", "auto_prep"): (bool, None, None),
    ("digest", "hour_utc"): (int, 0, 23),
    ("digest", "telegram"): (bool, None, None),
}

_LANGUAGE_RE = re.compile(r"^[a-z]{2}$")


def settings_get(cfg: Config) -> dict[str, Any]:
    values: dict[str, dict[str, Any]] = {}
    for section, key in FIELDS:
        values.setdefault(section, {})[key] = getattr(getattr(cfg, section), key)
    return {
        "config_file": str(config_path(cfg)),
        "config_exists": cfg.source is not None,
        "values": values,
        "languages": job_languages(cfg),
        "system": {
            "server": f"{cfg.server.host}:{cfg.server.port}",
            "data_dir": str(cfg.data_dir),
            "db_path": str(cfg.db_path),
            "trawl_config": cfg.trawl.config,
        },
        "llm": {
            "configured": llm_configured(),
            "base_url": os.getenv("LLM_BASE_URL") or DEFAULT_BASE,
            "model": os.getenv("LLM_MODEL") or DEFAULT_MODEL,
            "min_interval": float(os.getenv("LLM_MIN_INTERVAL", "10")),
        },
        "telegram": telegram_configured(),
    }


def settings_save(cfg: Config, changes: dict[str, Any]) -> dict[str, Any]:
    changes = dict(changes)
    languages = _validate_languages(changes.pop("languages")) if "languages" in changes else None
    edits = _validate(changes)
    if edits:
        path = config_path(cfg)
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        for (section, key), value in edits.items():
            text = set_value(text, section, key, value)
        _replace(path, text, load_config)
        cfg = load_config(path)
    if languages is not None and languages != job_languages(cfg):
        _save_languages(cfg, languages)
    return settings_get(cfg)


def job_languages(cfg: Config) -> list[str]:
    """Languages the trawl keeps, as jobtrawl reads `filter.keep_languages`; [] keeps all."""
    path = Path(cfg.trawl.config)
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None
    filter_cfg = (raw or {}).get("filter") or {}
    langs = filter_cfg.get("keep_languages")
    if langs is None:
        return ["en"] if filter_cfg.get("english_only", True) else []
    return sorted({str(lang).lower() for lang in langs})


def _save_languages(cfg: Config, languages: list[str]) -> None:
    path = Path(cfg.trawl.config)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    text = set_value(text, "filter", "keep_languages", languages)
    _replace(path, text, lambda tmp: yaml.safe_load(tmp.read_text(encoding="utf-8")))
    # jobtrawl skips hashes it once rejected for language; forget them so a newly
    # kept language brings those jobs back on the next run.
    if not Path(cfg.db_path).is_file():
        return
    with closing(sqlite3.connect(cfg.db_path)) as conn, conn, suppress(sqlite3.OperationalError):
        conn.execute("DELETE FROM rejected WHERE reason = 'language'")


def _replace(path: Path, text: str, check: Callable[[Path], object]) -> None:
    """Write `text` to `path` atomically, after `check(tmp_path)` accepts it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, suffix=".yaml", delete=False) as tmp:
        tmp.write(text)
    try:
        check(Path(tmp.name))
        os.replace(tmp.name, path)
    except BaseException:
        Path(tmp.name).unlink(missing_ok=True)
        raise


def _validate_languages(value: Any) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(lang, str) and _LANGUAGE_RE.match(lang) for lang in value):
        raise InvalidInput("languages must be a list of two-letter ISO-639-1 codes")
    return sorted(set(value))


def _validate(changes: dict[str, Any]) -> dict[tuple[str, str], Any]:
    edits: dict[tuple[str, str], Any] = {}
    for section, values in changes.items():
        if not isinstance(values, dict):
            raise InvalidInput(f"{section} must be an object")
        for key, value in values.items():
            spec = FIELDS.get((section, key))
            if spec is None:
                raise InvalidInput(f"{section}.{key} is not editable")
            kind, low, high = spec
            name = f"{section}.{key}"
            if kind is bool:
                if not isinstance(value, bool):
                    raise InvalidInput(f"{name} must be true or false")
            else:
                if isinstance(value, bool) or not isinstance(value, int | float):
                    raise InvalidInput(f"{name} must be a number")
                if kind is int and value != int(value):
                    raise InvalidInput(f"{name} must be a whole number")
                value = kind(value)
                if (low is not None and value < low) or (high is not None and value > high):
                    raise InvalidInput(f"{name} must be between {low:g} and {high:g}")
            edits[(section, key)] = value
    return edits


def _scalar(value: Any) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(_scalar(item) for item in value) + "]"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


_SECTION_RE = re.compile(r"^([A-Za-z_][\w-]*)\s*:")


def set_value(text: str, section: str, key: str, value: Any) -> str:
    """Set `section.key` in a two-level YAML mapping, keeping comments and their column."""
    rendered = _scalar(value)
    lines = text.splitlines()
    key_re = re.compile(rf"^(\s+){re.escape(key)}:(\s*)([^#]*?)(\s+#.*)?$")
    header: int | None = None
    last: int | None = None
    for index, line in enumerate(lines):
        top = _SECTION_RE.match(line)
        if top:
            if header is not None:
                break
            if top.group(1) == section:
                header = last = index
            continue
        if header is None or not line.strip() or line.lstrip().startswith("#"):
            continue
        last = index
        found = key_re.match(line)
        if found:
            indent, gap, old, comment = found.groups()
            if comment:
                pad = len(old) + len(comment) - len(comment.lstrip()) - len(rendered)
                comment = " " * max(pad, 1) + comment.lstrip()
            lines[index] = f"{indent}{key}:{gap or ' '}{rendered}{comment or ''}"
            return "\n".join(lines) + "\n"
    if header is None:
        lines += [f"{section}:", f"  {key}: {rendered}"]
    else:
        assert last is not None
        lines.insert(last + 1, f"  {key}: {rendered}")
    return "\n".join(lines) + "\n"
