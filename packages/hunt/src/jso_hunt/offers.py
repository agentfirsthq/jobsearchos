"""Offer records, comparison and counter-offer drafting."""

import re
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from jso_core.clock import now, parse, today
from jso_core.db import dumps, row, rows, transaction
from jso_core.errors import InvalidInput, NotFound
from jso_core.llm import LLM, LLMError
from jso_core.profile import Profile
from jso_core.records import Event

from jso_hunt.prompts import COUNTER_SYSTEM
from jso_hunt.store import ACTORS, Offer, add_event, get_application

_NUMBER_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*([kKmM])?")


@dataclass(frozen=True, slots=True)
class MarketStats:
    n: int
    p25: int | None
    p50: int | None
    p75: int | None
    currency: str


def save_offer(
    conn: sqlite3.Connection,
    app_id: int,
    *,
    actor: str,
    base: int | None = None,
    bonus: int | None = None,
    equity: str | None = None,
    currency: str | None = None,
    benefits: dict | None = None,
    deadline: str | None = None,
    notes: str | None = None,
) -> tuple[Offer, list[Event]]:
    _check_actor(actor)
    stamp = now()
    with transaction(conn):
        app = get_application(conn, app_id)
        if app is None:
            raise NotFound(f"application {app_id}")

        existing = _get_offer(conn, app_id)
        values = _merged(
            existing,
            base=base,
            bonus=bonus,
            equity=equity,
            currency=currency,
            benefits=benefits,
            deadline=deadline,
            notes=notes,
        )
        if existing is None:
            cur = conn.execute(
                """
                INSERT INTO offers (application_id, base, bonus, equity, currency, benefits_json,
                                    deadline, notes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    app_id,
                    values["base"],
                    values["bonus"],
                    values["equity"],
                    values["currency"],
                    dumps(values["benefits"]),
                    values["deadline"],
                    values["notes"],
                    stamp,
                    stamp,
                ),
            )
            offer_id = int(cur.lastrowid)
        else:
            offer_id = existing.id
            conn.execute(
                """
                UPDATE offers
                SET base = ?, bonus = ?, equity = ?, currency = ?, benefits_json = ?,
                    deadline = ?, notes = ?, updated_at = ?
                WHERE application_id = ?
                """,
                (
                    values["base"],
                    values["bonus"],
                    values["equity"],
                    values["currency"],
                    dumps(values["benefits"]),
                    values["deadline"],
                    values["notes"],
                    stamp,
                    app_id,
                ),
            )

        if app.status == "offer":
            conn.execute(
                "UPDATE applications SET next_action_at = ?, updated_at = ? WHERE id = ?",
                (values["deadline"], stamp, app_id),
            )

        add_event(conn, app_id, "offer_saved", actor, {"offer_id": offer_id}, at=stamp)
        found = row(conn.execute("SELECT * FROM offers WHERE id = ?", (offer_id,)))

    if found is None:
        raise NotFound(f"offer {offer_id}")
    event = Event(
        kind="hunt.offer_saved",
        subject=f"application:{app_id}",
        actor=actor,
        at=stamp,
        data={"application_id": app_id, "offer_id": offer_id},
    )
    return _offer(found), [event]


def compare(
    conn: sqlite3.Connection,
    app_ids: Sequence[int] | None = None,
    market: Mapping[int, MarketStats] | None = None,
) -> list[dict]:
    if app_ids is not None and not app_ids:
        return []

    sql = """
        SELECT o.*, a.title AS app_title, a.company AS app_company
        FROM offers o
        JOIN applications a ON a.id = o.application_id
    """
    params: list[Any] = []
    if app_ids is not None:
        placeholders = ", ".join("?" for _ in app_ids)
        sql += f" WHERE o.application_id IN ({placeholders})"
        params.extend(app_ids)

    found = rows(conn.execute(sql, params))
    items: list[dict] = []
    for item in found:
        offer = _offer(item)
        stats = None if market is None else market.get(offer.application_id)
        total_cash = _total_cash(offer.base, offer.bonus)
        items.append(
            {
                "application_id": offer.application_id,
                "title": item["app_title"],
                "company": item["app_company"],
                "currency": offer.currency,
                "base": offer.base,
                "bonus": offer.bonus,
                "total_cash": total_cash,
                "equity": offer.equity,
                "benefits": offer.benefits,
                "deadline": offer.deadline,
                "days_left": _days_left(offer.deadline),
                "market": None if stats is None else asdict(stats),
                "vs_p50_pct": _vs_p50(total_cash, offer.currency, stats),
            }
        )
    items.sort(key=lambda item: (item["total_cash"] is None, -(item["total_cash"] or 0)))
    return items


def draft_counter(
    conn: sqlite3.Connection,
    app_id: int,
    llm: LLM,
    profile: Profile,
    *,
    market: MarketStats | None = None,
    target: int | None = None,
) -> str:
    offer = _get_offer(conn, app_id)
    if offer is None:
        raise NotFound(f"offer for application {app_id}")
    app = get_application(conn, app_id)
    if app is None:
        raise NotFound(f"application {app_id}")

    user = _counter_message(app.title, app.company, offer, profile, market, target)
    allowed = _allowed_numbers(offer, market, target)

    reply = llm.chat_text(COUNTER_SYSTEM, user)
    if _has_invented_number(reply, allowed):
        reply = llm.chat_text(
            COUNTER_SYSTEM,
            f"{user}\n\nUse only these numbers: {sorted(allowed)}. Do not invent any other number.",
        )
    if _has_invented_number(reply, allowed):
        raise LLMError("counter-offer draft contains a number that was not given")
    return reply.strip()


def _merged(
    existing: Offer | None,
    *,
    base: int | None,
    bonus: int | None,
    equity: str | None,
    currency: str | None,
    benefits: dict | None,
    deadline: str | None,
    notes: str | None,
) -> dict[str, Any]:
    if existing is None:
        return {
            "base": base,
            "bonus": bonus,
            "equity": equity,
            "currency": currency.upper() if currency is not None else None,
            "benefits": benefits or {},
            "deadline": deadline,
            "notes": notes or "",
        }
    return {
        "base": existing.base if base is None else base,
        "bonus": existing.bonus if bonus is None else bonus,
        "equity": existing.equity if equity is None else equity,
        "currency": existing.currency if currency is None else currency.upper(),
        "benefits": existing.benefits if benefits is None else benefits,
        "deadline": existing.deadline if deadline is None else deadline,
        "notes": existing.notes if notes is None else notes,
    }


def _get_offer(conn: sqlite3.Connection, app_id: int) -> Offer | None:
    found = row(conn.execute("SELECT * FROM offers WHERE application_id = ?", (app_id,)))
    return None if found is None else _offer(found)


def _offer(found: dict[str, Any]) -> Offer:
    return Offer(
        id=found["id"],
        application_id=found["application_id"],
        base=found["base"],
        bonus=found["bonus"],
        equity=found["equity"],
        currency=found["currency"],
        benefits=found["benefits"] or {},
        deadline=found["deadline"],
        notes=found["notes"],
        created_at=found["created_at"],
        updated_at=found["updated_at"],
    )


def _total_cash(base: int | None, bonus: int | None) -> int | None:
    if base is None and bonus is None:
        return None
    return (base or 0) + (bonus or 0)


def _days_left(deadline: str | None) -> int | None:
    if deadline is None:
        return None
    return (parse(deadline).date() - parse(today()).date()).days


def _vs_p50(total_cash: int | None, currency: str | None, market: MarketStats | None) -> float | None:
    if total_cash is None or market is None or market.p50 is None:
        return None
    if currency is None or market.currency is None:
        return None
    if currency.upper() != market.currency.upper():
        return None
    return round((total_cash - market.p50) / market.p50 * 100, 1)


def _counter_message(
    title: str,
    company: str | None,
    offer: Offer,
    profile: Profile,
    market: MarketStats | None,
    target: int | None,
) -> str:
    lines = [
        f"Role: {title}",
        f"Company: {company or 'unknown'}",
        f"Candidate: {profile.contact.name or 'the candidate'}",
        "Offer:",
        f"- base: {offer.base if offer.base is not None else 'unknown'}",
        f"- bonus: {offer.bonus if offer.bonus is not None else 'unknown'}",
        f"- equity: {offer.equity or 'none'}",
        f"- currency: {offer.currency or 'unknown'}",
        f"- benefits: {dumps(offer.benefits)}",
        f"- deadline: {offer.deadline or 'none'}",
    ]
    if market is not None:
        lines.extend(
            [
                "Market:",
                f"- n: {market.n}",
                f"- p25: {market.p25 if market.p25 is not None else 'unknown'}",
                f"- p50: {market.p50 if market.p50 is not None else 'unknown'}",
                f"- p75: {market.p75 if market.p75 is not None else 'unknown'}",
                f"- currency: {market.currency}",
            ]
        )
    if target is not None:
        lines.append(f"Target total cash: {target}")
    lines.append("Write the counter-offer email body.")
    return "\n".join(lines)


def _allowed_numbers(offer: Offer, market: MarketStats | None, target: int | None) -> set[float]:
    values: set[Any] = {offer.base, offer.bonus, _total_cash(offer.base, offer.bonus), target}
    if market is not None:
        values.update({market.n, market.p25, market.p50, market.p75})
    for source in (offer.equity, offer.notes, offer.deadline):
        if source:
            values.update(_numbers(source))
    _collect_benefits(offer.benefits, values)
    return {float(value) for value in values if value is not None}


def _collect_benefits(benefits: Any, values: set[Any]) -> None:
    if isinstance(benefits, dict):
        for value in benefits.values():
            _collect_benefits(value, values)
    elif isinstance(benefits, (list, tuple)):
        for value in benefits:
            _collect_benefits(value, values)
    elif isinstance(benefits, (int, float)) and not isinstance(benefits, bool):
        values.add(benefits)


def _has_invented_number(text: str, allowed: set[float]) -> bool:
    return any(not _is_allowed(value, allowed) for value in _numbers(text))


def _is_allowed(value: float, allowed: set[float]) -> bool:
    return any(abs(value - item) <= max(1e-9, abs(item) * 1e-9) for item in allowed)


def _numbers(text: str) -> list[float]:
    found: list[float] = []
    for match in _NUMBER_RE.finditer(text):
        value = float(match.group(1).replace(",", ""))
        suffix = match.group(2)
        if suffix in ("k", "K"):
            value *= 1_000
        elif suffix in ("m", "M"):
            value *= 1_000_000
        found.append(value)
    return found


def _check_actor(actor: str) -> None:
    if actor not in ACTORS:
        raise InvalidInput(f"unknown actor: {actor}")
