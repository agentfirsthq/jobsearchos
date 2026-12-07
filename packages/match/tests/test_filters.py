from __future__ import annotations

from jso_core.profile import Filters
from jso_core.records import JobRecord, Salary
from jso_match import filters as hard_filters


def make_job(**overrides) -> JobRecord:
    data = {
        "job_id": "j1",
        "title": "Senior Python Engineer",
        "company": "Acme",
        "url": None,
        "description": None,
        "location": None,
        "remote_type": "fully_remote",
        "country": "Germany",
        "salary": Salary(min=70000, max=90000, currency="EUR"),
        "posted_at": None,
        "source": "test",
        "open": True,
    }
    data.update(overrides)
    return JobRecord(**data)


def test_empty_filters_pass_everything() -> None:
    job = make_job(remote_type="onsite", country="France", salary=Salary(max=1, currency="EUR"))
    assert hard_filters.check(job, Filters()) == []


def test_closed_fails() -> None:
    assert hard_filters.check(make_job(open=False), Filters()) == ["closed"]
    assert hard_filters.check(make_job(open=True), Filters()) == []


def test_stop_company_fails() -> None:
    assert hard_filters.check(make_job(company="  ACME "), Filters(stop_companies=("acme",))) == ["stop_company"]
    assert hard_filters.check(make_job(company="Globex"), Filters(stop_companies=("acme",))) == []


def test_stop_company_handles_missing_company() -> None:
    assert hard_filters.check(make_job(company=None), Filters(stop_companies=("acme",))) == []


def test_title_excluded_fails() -> None:
    filters = Filters(exclude_titles=("Intern",))
    assert hard_filters.check(make_job(title="Engineering INTERN"), filters) == ["title_excluded"]
    assert hard_filters.check(make_job(title="Staff Engineer"), filters) == []


def test_role_fails_when_title_matches_none() -> None:
    filters = Filters(roles=("engineer", "developer"))
    assert hard_filters.check(make_job(title="Product Designer"), filters) == ["role"]
    assert hard_filters.check(make_job(title="Backend Developer"), filters) == []


def test_remote_fails_when_type_not_allowed() -> None:
    filters = Filters(remote=("hybrid", "onsite"))
    assert hard_filters.check(make_job(remote_type="fully_remote"), filters) == ["remote"]
    assert hard_filters.check(make_job(remote_type="hybrid"), filters) == []


def test_remote_unknown_passes() -> None:
    assert hard_filters.check(make_job(remote_type="unknown"), Filters(remote=("onsite",))) == []


def test_country_fails_when_not_listed() -> None:
    filters = Filters(countries=("Germany", "Netherlands"))
    job = make_job(remote_type="hybrid", country="France")
    assert hard_filters.check(job, filters) == ["country"]
    assert hard_filters.check(make_job(remote_type="hybrid", country="germany"), filters) == []


def test_country_passes_for_fully_remote_and_unknown_country() -> None:
    filters = Filters(countries=("Germany",))
    assert hard_filters.check(make_job(remote_type="fully_remote", country="France"), filters) == []
    assert hard_filters.check(make_job(remote_type="hybrid", country=None), filters) == []


def test_salary_fails_below_minimum() -> None:
    filters = Filters(min_salary=80000, min_salary_currency="EUR")
    assert hard_filters.check(make_job(salary=Salary(min=50000, max=60000, currency="EUR")), filters) == ["salary"]
    assert hard_filters.check(make_job(salary=Salary(min=60000, max=85000, currency="EUR")), filters) == []


def test_salary_passes_for_other_currency_or_unknown_max() -> None:
    filters = Filters(min_salary=80000, min_salary_currency="EUR")
    assert hard_filters.check(make_job(salary=Salary(max=60000, currency="USD")), filters) == []
    assert hard_filters.check(make_job(salary=Salary(max=None, currency="EUR")), filters) == []


def test_all_failures_returned_in_rule_order() -> None:
    job = make_job(
        open=False,
        company="Acme",
        title="Design Intern",
        remote_type="onsite",
        country="France",
        salary=Salary(max=1000, currency="EUR"),
    )
    filters = Filters(
        stop_companies=("Acme",),
        exclude_titles=("intern",),
        roles=("engineer",),
        remote=("fully_remote",),
        countries=("Germany",),
        min_salary=50000,
    )
    assert hard_filters.check(job, filters) == [
        "closed",
        "stop_company",
        "title_excluded",
        "role",
        "remote",
        "country",
        "salary",
    ]


def test_cities_limit_only_jobs_that_are_not_fully_remote() -> None:
    filters = Filters(cities=("Warsaw", "Warszawa"))
    assert hard_filters.check(make_job(remote_type="hybrid", location="Kraków"), filters) == ["city"]
    assert hard_filters.check(make_job(remote_type="hybrid", location="Kraków, Warszawa"), filters) == []
    assert hard_filters.check(make_job(remote_type="fully_remote", location="Kraków"), filters) == []
    assert hard_filters.check(make_job(remote_type="hybrid", location=None), filters) == []
