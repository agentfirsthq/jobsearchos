import json
import sqlite3

import pytest
from jso_core.db import connect
from jso_core.llm import FakeLLM
from jso_core.profile import Contact, Filters, Profile
from jso_hunt.offers import MarketStats, compare, draft_counter, save_offer
from jso_hunt.store import get_application, list_events, migrate

STAMP = "2026-01-01T00:00:00Z"


@pytest.fixture
def conn():
    connection = connect(":memory:")
    migrate(connection)
    yield connection
    connection.close()


def _app(
    connection: sqlite3.Connection,
    job_id: str = "job-1",
    *,
    status: str = "offer",
    title: str = "Backend Engineer",
    company: str | None = "Acme",
) -> int:
    cur = connection.execute(
        """
        INSERT INTO applications (job_id, title, company, status, channel, document_ids_json,
                                  created_at, updated_at)
        VALUES (?, ?, ?, ?, 'site', ?, ?, ?)
        """,
        (job_id, title, company, status, json.dumps([]), STAMP, STAMP),
    )
    return int(cur.lastrowid)


def _profile() -> Profile:
    return Profile(
        about_md="",
        resume_md="Backend engineer.",
        filters=Filters(),
        contact=Contact(name="Ada"),
        hash="hash",
    )


def test_save_offer_partial_update(conn: sqlite3.Connection) -> None:
    app_id = _app(conn)

    first, _ = save_offer(
        conn,
        app_id,
        actor="you",
        base=90000,
        bonus=10000,
        currency="eur",
        notes="first pass",
    )
    assert first.currency == "EUR"
    assert first.benefits == {}

    second, _ = save_offer(conn, app_id, actor="you", base=95000, deadline="2026-12-20")

    assert second.id == first.id
    assert second.base == 95000
    assert second.bonus == 10000
    assert second.currency == "EUR"
    assert second.notes == "first pass"
    assert second.deadline == "2026-12-20"


def test_save_offer_events_and_status_side_effect(conn: sqlite3.Connection) -> None:
    app_id = _app(conn)

    offer, events = save_offer(conn, app_id, actor="you", base=90000, deadline="2026-12-20")

    assert get_application(conn, app_id).next_action_at == "2026-12-20"
    assert [event.kind for event in events] == ["hunt.offer_saved"]
    assert events[0].subject == f"application:{app_id}"
    assert events[0].data == {"application_id": app_id, "offer_id": offer.id}

    timeline = list_events(conn, app_id)
    assert timeline[-1].type == "offer_saved"
    assert timeline[-1].data == {"offer_id": offer.id}


def test_compare_math_matching_and_mismatched_currencies(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jso_hunt.offers.today", lambda: "2026-12-05")
    matching = _app(conn, "job-1", title="Backend Engineer", company="Acme")
    mismatched = _app(conn, "job-2", title="Platform Engineer", company="Globex")
    save_offer(conn, matching, actor="you", base=90000, bonus=10000, currency="eur", deadline="2026-12-20")
    save_offer(conn, mismatched, actor="you", base=120000, currency="EUR")
    market = {
        matching: MarketStats(n=42, p25=80000, p50=92000, p75=105000, currency="EUR"),
        mismatched: MarketStats(n=10, p25=90000, p50=100000, p75=110000, currency="USD"),
    }

    rows = {row["application_id"]: row for row in compare(conn, market=market)}

    matching_row = rows[matching]
    assert matching_row["total_cash"] == 100000
    assert matching_row["days_left"] == 15
    assert matching_row["market"]["p50"] == 92000
    assert matching_row["vs_p50_pct"] == 8.7

    mismatched_row = rows[mismatched]
    assert mismatched_row["total_cash"] == 120000
    assert mismatched_row["days_left"] is None
    assert mismatched_row["vs_p50_pct"] is None


def test_compare_without_market(conn: sqlite3.Connection) -> None:
    app_id = _app(conn)
    save_offer(conn, app_id, actor="you", base=90000, bonus=5000)

    rows = compare(conn, [app_id])

    assert len(rows) == 1
    assert rows[0]["market"] is None
    assert rows[0]["vs_p50_pct"] is None


def test_compare_sorts_by_total_cash_with_none_last(conn: sqlite3.Connection) -> None:
    low = _app(conn, "job-1")
    high = _app(conn, "job-2")
    empty = _app(conn, "job-3")
    save_offer(conn, low, actor="you", base=90000, bonus=10000)
    save_offer(conn, high, actor="you", base=150000)
    save_offer(conn, empty, actor="you")

    found = compare(conn)

    assert [row["application_id"] for row in found] == [high, low, empty]
    assert [row["total_cash"] for row in found] == [150000, 100000, None]


def test_compare_only_returns_applications_with_offers(conn: sqlite3.Connection) -> None:
    with_offer = _app(conn, "job-1")
    _app(conn, "job-2")
    save_offer(conn, with_offer, actor="you", base=90000)

    assert [row["application_id"] for row in compare(conn)] == [with_offer]


def test_counter_rejects_invented_number_then_retries(conn: sqlite3.Connection) -> None:
    app_id = _app(conn)
    save_offer(conn, app_id, actor="you", base=90000, currency="EUR")
    market = MarketStats(n=42, p25=80000, p50=92000, p75=105000, currency="EUR")
    llm = FakeLLM(
        [
            "We appreciate the offer of 95000 but would like to discuss the package.",
            "Thank you for the offer. We would like to move the base to 100000.",
        ]
    )

    result = draft_counter(conn, app_id, llm, _profile(), market=market, target=100000)

    assert "100000" in result
    assert len(llm.calls) == 2


def test_counter_clean_reply_returns_without_retry(conn: sqlite3.Connection) -> None:
    app_id = _app(conn)
    save_offer(conn, app_id, actor="you", base=90000, currency="EUR")
    llm = FakeLLM(["Thank you for the offer. Could we revisit the base of 90000?"])

    result = draft_counter(conn, app_id, llm, _profile())

    assert result.startswith("Thank you")
    assert len(llm.calls) == 1
