from datetime import UTC, datetime, timedelta

import pytest
from jso_core import clock


def test_now_uses_frozen_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "_utcnow", lambda: datetime(2026, 12, 5, 10, 0, 0, tzinfo=UTC))
    assert clock.now() == "2026-12-05T10:00:00Z"


def test_today_uses_frozen_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "_utcnow", lambda: datetime(2026, 12, 5, 23, 59, 59, tzinfo=UTC))
    assert clock.today() == "2026-12-05"


def test_now_truncates_to_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "_utcnow", lambda: datetime(2026, 12, 5, 10, 0, 0, 123456, tzinfo=UTC))
    assert clock.now() == "2026-12-05T10:00:00Z"


def test_parse_date_only_is_midnight_utc() -> None:
    parsed = clock.parse("2026-12-05")
    assert parsed == datetime(2026, 12, 5, tzinfo=UTC)
    assert parsed.utcoffset() == timedelta(0)
    assert parsed.tzinfo is not None


def test_parse_z_form() -> None:
    assert clock.parse("2026-12-05T10:00:00Z") == datetime(2026, 12, 5, 10, tzinfo=UTC)


def test_parse_jobtrawl_offset_form() -> None:
    assert clock.parse("2026-12-05T10:00:00+00:00") == datetime(2026, 12, 5, 10, tzinfo=UTC)


def test_parse_converts_offset_to_utc() -> None:
    assert clock.parse("2026-12-05T12:00:00+02:00") == datetime(2026, 12, 5, 10, tzinfo=UTC)


def test_parse_rejects_garbage() -> None:
    with pytest.raises(ValueError):
        clock.parse("not-a-timestamp")


def test_add_days_to_date() -> None:
    assert clock.add_days("2026-12-05", 5) == "2026-12-10"


def test_add_days_to_datetime() -> None:
    assert clock.add_days("2026-12-05T10:00:00Z", 5) == "2026-12-10T10:00:00Z"


def test_add_days_negative() -> None:
    assert clock.add_days("2026-01-01", -1) == "2025-12-31"
