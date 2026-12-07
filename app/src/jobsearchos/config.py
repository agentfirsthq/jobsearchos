"""Configuration loading for the OS layer."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jso_core.errors import InvalidInput

log = logging.getLogger(__name__)

_DEFAULT_TRAWL_CONFIG = "config/trawl.yaml"

_TOP_KEYS = frozenset({"data_dir", "db_file", "trawl", "match", "hunt", "digest", "server"})
_TRAWL_KEYS = frozenset({"config", "every_hours", "heuristic_score"})
_MATCH_KEYS = frozenset({"prefilter_min", "per_run", "auto_evaluate"})
_HUNT_KEYS = frozenset({"follow_up_days", "ghost_after_days", "auto_prep"})
_DIGEST_KEYS = frozenset({"hour_utc", "telegram"})
_SERVER_KEYS = frozenset({"host", "port"})


@dataclass(frozen=True, slots=True)
class TrawlCfg:
    config: str
    every_hours: float
    heuristic_score: bool


@dataclass(frozen=True, slots=True)
class MatchCfg:
    prefilter_min: int
    per_run: int
    auto_evaluate: bool


@dataclass(frozen=True, slots=True)
class HuntCfg:
    follow_up_days: int
    ghost_after_days: int
    auto_prep: bool


@dataclass(frozen=True, slots=True)
class DigestCfg:
    hour_utc: int
    telegram: bool


@dataclass(frozen=True, slots=True)
class ServerCfg:
    host: str
    port: int


@dataclass(frozen=True, slots=True)
class Config:
    root: Path
    data_dir: Path
    db_path: Path
    docs_dir: Path
    trawl: TrawlCfg
    match: MatchCfg
    hunt: HuntCfg
    digest: DigestCfg
    server: ServerCfg
    source: Path | None = None


def load_config(path: Path | None = None) -> Config:
    explicit = path if path is not None else os.environ.get("JSO_CONFIG")
    config_file = _locate(Path(explicit) if explicit else None)
    raw = _read(config_file) if config_file is not None else {}
    root = config_file.resolve().parent.parent if config_file is not None else Path.cwd().resolve()

    if not isinstance(raw, dict):
        raise InvalidInput("config must contain a mapping")
    _check_keys(raw, _TOP_KEYS, "config")

    data_dir = _resolve(root, _as_str(raw.get("data_dir", "data"), "data_dir"))
    db_file = _as_str(raw.get("db_file", "jobsearch.db"), "db_file")
    db_path = Path(db_file) if Path(db_file).is_absolute() else data_dir / db_file

    trawl = _section(raw, "trawl", _TRAWL_KEYS)
    match = _section(raw, "match", _MATCH_KEYS)
    hunt = _section(raw, "hunt", _HUNT_KEYS)
    digest = _section(raw, "digest", _DIGEST_KEYS)
    server = _section(raw, "server", _SERVER_KEYS)

    trawl_config = _resolve(root, _as_str(trawl.get("config", _DEFAULT_TRAWL_CONFIG), "trawl.config"))

    return Config(
        root=root,
        data_dir=data_dir,
        db_path=db_path,
        docs_dir=data_dir / "documents",
        trawl=TrawlCfg(
            config=str(trawl_config),
            every_hours=_as_float(trawl.get("every_hours", 6), "trawl.every_hours"),
            heuristic_score=_as_bool(trawl.get("heuristic_score", True), "trawl.heuristic_score"),
        ),
        match=MatchCfg(
            prefilter_min=_as_int(match.get("prefilter_min", 60), "match.prefilter_min"),
            per_run=_as_int(match.get("per_run", 50), "match.per_run"),
            auto_evaluate=_as_bool(match.get("auto_evaluate", True), "match.auto_evaluate"),
        ),
        hunt=HuntCfg(
            follow_up_days=_as_int(hunt.get("follow_up_days", 7), "hunt.follow_up_days"),
            ghost_after_days=_as_int(hunt.get("ghost_after_days", 21), "hunt.ghost_after_days"),
            auto_prep=_as_bool(hunt.get("auto_prep", True), "hunt.auto_prep"),
        ),
        digest=DigestCfg(
            hour_utc=_as_int(digest.get("hour_utc", 7), "digest.hour_utc"),
            telegram=_as_bool(digest.get("telegram", True), "digest.telegram"),
        ),
        server=ServerCfg(
            host=_as_str(server.get("host", "127.0.0.1"), "server.host"),
            port=_as_int(server.get("port", 8790), "server.port"),
        ),
        source=config_file.resolve() if config_file is not None else None,
    )


class LiveConfig:
    """Re-reads the config file when it changes on disk, so edits apply without a restart.

    An edit that does not parse keeps the last good config.
    """

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg
        self._path = config_path(cfg)
        self._stamp = _stamp(self._path)

    def get(self) -> Config:
        stamp = _stamp(self._path)
        if stamp is not None and stamp != self._stamp:
            self._stamp = stamp
            try:
                self._cfg = load_config(self._path)
            except InvalidInput:
                log.warning("config change ignored: %s does not load", self._path, exc_info=True)
        return self._cfg


def config_path(cfg: Config) -> Path:
    """The file this config came from, or where a new one goes when it came from defaults."""
    return cfg.source or cfg.root / "config" / "config.yaml"


def _stamp(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def _locate(explicit: Path | None) -> Path | None:
    if explicit is not None:
        if not explicit.is_file():
            raise InvalidInput(f"missing config file: {explicit}")
        return explicit
    default = Path("config/config.yaml")
    return default if default.is_file() else None


def _read(path: Path) -> dict[str, Any]:
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise InvalidInput(f"invalid yaml in {path}: {exc}") from exc
    if loaded is None:
        return {}
    return loaded


def _section(raw: dict[str, Any], name: str, allowed: frozenset[str]) -> dict[str, Any]:
    value = raw.get(name, {})
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise InvalidInput(f"{name} must contain a mapping")
    _check_keys(value, allowed, name)
    return value


def _check_keys(value: dict[str, Any], allowed: frozenset[str], where: str) -> None:
    unknown = set(value) - allowed
    if unknown:
        raise InvalidInput(f"unknown key(s) in {where}: {', '.join(sorted(unknown))}")


def _resolve(root: Path, value: str) -> Path:
    candidate = Path(value)
    return candidate if candidate.is_absolute() else (root / candidate).resolve()


def _as_str(value: Any, name: str) -> str:
    if not isinstance(value, str):
        raise InvalidInput(f"{name} must be a string")
    return value


def _as_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidInput(f"{name} must be an integer")
    return value


def _as_float(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InvalidInput(f"{name} must be a number")
    return float(value)


def _as_bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise InvalidInput(f"{name} must be a boolean")
    return value
