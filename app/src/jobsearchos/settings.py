"""Read and edit the tunable part of config.yaml for the Settings page.

Edits rewrite only the changed `key: value` lines, so comments and layout in the
user's file survive. Secrets stay in the environment and are reported as set or not.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Any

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


def settings_get(cfg: Config) -> dict[str, Any]:
    values: dict[str, dict[str, Any]] = {}
    for section, key in FIELDS:
        values.setdefault(section, {})[key] = getattr(getattr(cfg, section), key)
    return {
        "config_file": str(config_path(cfg)),
        "config_exists": cfg.source is not None,
        "values": values,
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
    edits = _validate(changes)
    path = config_path(cfg)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    for (section, key), value in edits.items():
        text = set_value(text, section, key, value)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Validate the whole file before it replaces the old one.
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, suffix=".yaml", delete=False) as tmp:
        tmp.write(text)
    try:
        load_config(Path(tmp.name))
        os.replace(tmp.name, path)
    except BaseException:
        Path(tmp.name).unlink(missing_ok=True)
        raise
    return settings_get(load_config(path))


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
