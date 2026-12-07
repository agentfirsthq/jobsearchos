import contextlib
import hashlib
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast, get_args

import yaml

from jso_core.errors import InvalidInput
from jso_core.records import RemoteType

_REMOTE_TYPES = frozenset(get_args(RemoteType))

_FILTER_FIELDS = frozenset(
    {
        "roles",
        "exclude_titles",
        "countries",
        "remote",
        "min_salary",
        "min_salary_currency",
        "languages",
        "stop_companies",
        "cities",
    }
)

_CONTACT_FIELDS = frozenset({"name", "email", "phone", "location", "linkedin", "github", "website"})


@dataclass(frozen=True, slots=True)
class Filters:
    roles: tuple[str, ...] = ()
    exclude_titles: tuple[str, ...] = ()
    countries: tuple[str, ...] = ()
    remote: tuple[RemoteType, ...] = ()
    min_salary: int | None = None
    min_salary_currency: str = "EUR"
    languages: tuple[str, ...] = ()
    stop_companies: tuple[str, ...] = ()
    cities: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Contact:
    name: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    linkedin: str = ""
    github: str = ""
    website: str = ""


@dataclass(frozen=True, slots=True)
class Profile:
    about_md: str
    resume_md: str
    filters: Filters
    contact: Contact
    hash: str

    def stories(self) -> list[tuple[str, str]]:
        lines = self.about_md.splitlines()
        start = None
        for index, line in enumerate(lines):
            if line.strip() == "## Stories":
                start = index + 1
                break
        if start is None:
            return []

        section: list[str] = []
        for line in lines[start:]:
            if line.startswith(("# ", "## ")):
                break
            section.append(line)

        stories: list[tuple[str, str]] = []
        title: str | None = None
        body: list[str] = []
        for line in section:
            if line.startswith("### "):
                if title is not None:
                    stories.append((title, "\n".join(body).strip()))
                title = line[4:].strip()
                body = []
            elif title is not None:
                body.append(line)
        if title is not None:
            stories.append((title, "\n".join(body).strip()))
        return stories


def _canonical_filters(filters: Filters) -> str:
    data = asdict(filters)
    # An unset filter stays out of the hash so existing evaluations are not marked stale.
    if not data["cities"]:
        del data["cities"]
    return yaml.safe_dump(_plain(data), sort_keys=True)


def _plain(value: Any) -> Any:
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    return value


def _profile_hash(about_md: str, resume_md: str, filters: Filters) -> str:
    raw = about_md + "\0" + resume_md + "\0" + _canonical_filters(filters)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _string_tuple(value: Any, *, name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        raise InvalidInput(f"filters.{name} must be a list")
    return tuple(str(item) for item in value)


def _lower_tuple(value: Any, *, name: str) -> tuple[str, ...]:
    return tuple(item.lower() for item in _string_tuple(value, name=name))


def _parse_filters(data: dict) -> Filters:
    unknown = set(data) - _FILTER_FIELDS
    if unknown:
        raise InvalidInput(f"unknown filter key(s): {', '.join(sorted(unknown))}")

    remote = _string_tuple(data.get("remote"), name="remote")
    for item in remote:
        if item not in _REMOTE_TYPES:
            raise InvalidInput(f"invalid remote type: {item!r}")

    min_salary = data.get("min_salary")
    if min_salary is not None and not isinstance(min_salary, int):
        raise InvalidInput("filters.min_salary must be an integer")

    currency = data.get("min_salary_currency", "EUR")
    if not isinstance(currency, str):
        raise InvalidInput("filters.min_salary_currency must be a string")

    return Filters(
        roles=_lower_tuple(data.get("roles"), name="roles"),
        exclude_titles=_lower_tuple(data.get("exclude_titles"), name="exclude_titles"),
        countries=_string_tuple(data.get("countries"), name="countries"),
        remote=cast(tuple[RemoteType, ...], remote),
        min_salary=min_salary,
        min_salary_currency=currency,
        languages=_string_tuple(data.get("languages"), name="languages"),
        stop_companies=_lower_tuple(data.get("stop_companies"), name="stop_companies"),
        cities=_string_tuple(data.get("cities"), name="cities"),
    )


def _parse_contact(data: dict) -> Contact:
    unknown = set(data) - _CONTACT_FIELDS
    if unknown:
        raise InvalidInput(f"unknown contact key(s): {', '.join(sorted(unknown))}")

    values: dict[str, str] = {}
    for name in _CONTACT_FIELDS:
        value = data.get(name, "")
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise InvalidInput(f"contact.{name} must be a string")
        values[name] = value
    return Contact(**values)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise InvalidInput(f"missing {path.name}") from None


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise InvalidInput(f"{path.name} must contain a mapping")
    unknown = set(loaded) - {"filters", "contact"}
    if unknown:
        raise InvalidInput(f"unknown top-level key(s): {', '.join(sorted(unknown))}")
    return loaded


def load_profile(config_dir: Path) -> Profile:
    about_md = _read_text(config_dir / "profile.md")
    resume_md = _read_text(config_dir / "resume.md")

    raw = _read_yaml(config_dir / "profile.yaml")
    filters = _parse_filters(raw.get("filters") or {})
    contact = _parse_contact(raw.get("contact") or {})

    return Profile(
        about_md=about_md,
        resume_md=resume_md,
        filters=filters,
        contact=contact,
        hash=_profile_hash(about_md, resume_md, filters),
    )


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as handle:
        temp_path = Path(handle.name)
    try:
        temp_path.write_text(text, encoding="utf-8")
        temp_path.replace(path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temp_path.unlink()


def save_profile(
    config_dir: Path,
    *,
    about_md: str | None = None,
    resume_md: str | None = None,
    filters: dict | None = None,
    contact: dict | None = None,
) -> Profile:
    config_dir.mkdir(parents=True, exist_ok=True)
    if about_md is not None:
        _write_atomic(config_dir / "profile.md", about_md)
    if resume_md is not None:
        _write_atomic(config_dir / "resume.md", resume_md)

    if filters is not None or contact is not None:
        raw = _read_yaml(config_dir / "profile.yaml")
        current_filters = _parse_filters(raw.get("filters") or {})
        current_contact = _parse_contact(raw.get("contact") or {})

        new_filters = _parse_filters(filters) if filters is not None else current_filters
        new_contact = _parse_contact(contact) if contact is not None else current_contact

        payload = {
            "filters": _plain(asdict(new_filters)),
            "contact": _plain(asdict(new_contact)),
        }
        _write_atomic(config_dir / "profile.yaml", yaml.safe_dump(payload, sort_keys=True))

    return load_profile(config_dir)
