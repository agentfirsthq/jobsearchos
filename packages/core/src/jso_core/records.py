from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from jso_core.errors import InvalidInput

RemoteType = Literal["fully_remote", "hybrid", "onsite", "unknown"]

EVENT_KINDS = frozenset(
    {
        "trawl.run_finished",
        "trawl.job_closed",
        "match.evaluated",
        "match.document_created",
        "hunt.application_created",
        "hunt.status_changed",
        "hunt.prep_created",
        "hunt.offer_saved",
    }
)


@dataclass(frozen=True, slots=True)
class Salary:
    min: int | None = None
    max: int | None = None
    currency: str | None = None


@dataclass(frozen=True, slots=True)
class JobRecord:
    job_id: str
    title: str
    company: str | None
    url: str | None
    description: str | None
    location: str | None
    remote_type: RemoteType
    country: str | None
    salary: Salary
    posted_at: str | None
    source: str
    open: bool
    prefilter_score: int | None = None
    ghost: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "job_id": self.job_id,
            "title": self.title,
            "company": self.company,
            "url": self.url,
            "description": self.description,
            "location": self.location,
            "remote_type": self.remote_type,
            "country": self.country,
            "salary_min": self.salary.min,
            "salary_max": self.salary.max,
            "salary_currency": self.salary.currency,
            "posted_at": self.posted_at,
            "source": self.source,
            "open": self.open,
            "prefilter_score": self.prefilter_score,
            "ghost": list(self.ghost),
        }

    @classmethod
    def from_dict(cls, d: dict) -> JobRecord:
        return cls(
            job_id=d["job_id"],
            title=d["title"],
            company=d.get("company"),
            url=d.get("url"),
            description=d.get("description"),
            location=d.get("location"),
            remote_type=d.get("remote_type", "unknown"),
            country=d.get("country"),
            salary=Salary(
                min=d.get("salary_min"),
                max=d.get("salary_max"),
                currency=d.get("salary_currency"),
            ),
            posted_at=d.get("posted_at"),
            source=d["source"],
            open=d["open"],
            prefilter_score=d.get("prefilter_score"),
            ghost=tuple(d.get("ghost") or ()),
        )


@dataclass(frozen=True, slots=True)
class Event:
    """Something that happened; the app's wiring reacts to these."""

    kind: str
    subject: str
    actor: Literal["you", "agent", "system"]
    at: str
    data: dict

    def __post_init__(self) -> None:
        if self.kind not in EVENT_KINDS:
            raise InvalidInput(f"unknown event kind: {self.kind!r}")
