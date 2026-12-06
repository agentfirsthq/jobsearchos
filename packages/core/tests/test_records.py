from __future__ import annotations

import pytest
from jso_core.errors import InvalidInput
from jso_core.records import Event, JobRecord, Salary


def _job() -> JobRecord:
    return JobRecord(
        job_id="job-1",
        title="Senior Backend Engineer",
        company="Northwind Systems",
        url="https://example.com/jobs/1",
        description="Build reliable services.",
        location="Berlin, Germany",
        remote_type="hybrid",
        country="Germany",
        salary=Salary(min=80000, max=110000, currency="EUR"),
        posted_at="2025-11-01T09:00:00Z",
        source="jobtrawl",
        open=True,
        prefilter_score=4,
        ghost=("reposted", "vague_salary"),
    )


def test_job_record_round_trip() -> None:
    job = _job()
    restored = JobRecord.from_dict(job.to_dict())
    assert restored == job


def test_to_dict_flattens_salary_and_ghost() -> None:
    data = _job().to_dict()
    assert data["salary_min"] == 80000
    assert data["salary_max"] == 110000
    assert data["salary_currency"] == "EUR"
    assert data["ghost"] == ["reposted", "vague_salary"]
    assert "salary" not in data


def test_from_dict_ignores_unknown_keys_and_accepts_ghost_tuple() -> None:
    data = _job().to_dict()
    data["ghost"] = ("reposted",)
    data["unexpected"] = "ignored"
    restored = JobRecord.from_dict(data)
    assert restored.ghost == ("reposted",)


def test_from_dict_fills_defaults() -> None:
    job = JobRecord.from_dict(
        {
            "job_id": "job-2",
            "title": "Engineer",
            "source": "jobtrawl",
            "open": False,
        }
    )
    assert job.remote_type == "unknown"
    assert job.salary == Salary()
    assert job.ghost == ()
    assert job.prefilter_score is None


def test_event_accepts_known_kind() -> None:
    event = Event(kind="match.evaluated", subject="job:job-1", actor="agent", at="now", data={"score": 7})
    assert event.kind == "match.evaluated"


def test_event_rejects_unknown_kind() -> None:
    with pytest.raises(InvalidInput):
        Event(kind="match.mystery", subject="job:job-1", actor="system", at="now", data={})
