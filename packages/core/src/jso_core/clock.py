from datetime import UTC, datetime, timedelta

_DATETIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_DATE_FORMAT = "%Y-%m-%d"
_DATE_LENGTH = len("2026-12-05")


def _utcnow() -> datetime:
    return datetime.now(UTC)


def now() -> str:
    return _utcnow().strftime(_DATETIME_FORMAT)


def today() -> str:
    return _utcnow().strftime(_DATE_FORMAT)


def parse(ts: str) -> datetime:
    if len(ts) == _DATE_LENGTH:
        return datetime.strptime(ts, _DATE_FORMAT).replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(ts)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def add_days(ts: str, days: int) -> str:
    shifted = parse(ts) + timedelta(days=days)
    if len(ts) == _DATE_LENGTH:
        return shifted.strftime(_DATE_FORMAT)
    return shifted.strftime(_DATETIME_FORMAT)
