from __future__ import annotations

from jso_core.profile import Filters
from jso_core.records import JobRecord


def check(job: JobRecord, filters: Filters) -> list[str]:
    failed: list[str] = []
    title = job.title.casefold()

    if not job.open:
        failed.append("closed")

    company = (job.company or "").casefold().strip()
    stops = {item.casefold().strip() for item in filters.stop_companies if item.strip()}
    if company and company in stops:
        failed.append("stop_company")

    excludes = [item.casefold().strip() for item in filters.exclude_titles if item.strip()]
    if any(item in title for item in excludes):
        failed.append("title_excluded")

    roles = [item.casefold().strip() for item in filters.roles if item.strip()]
    if roles and not any(item in title for item in roles):
        failed.append("role")

    if filters.remote and job.remote_type != "unknown" and job.remote_type not in filters.remote:
        failed.append("remote")

    countries = {item.casefold().strip() for item in filters.countries if item.strip()}
    if (
        countries
        and job.remote_type != "fully_remote"
        and job.country is not None
        and job.country.casefold().strip() not in countries
    ):
        failed.append("country")

    cities = [item.casefold().strip() for item in filters.cities if item.strip()]
    location = (job.location or "").casefold()
    if cities and job.remote_type != "fully_remote" and location and not any(item in location for item in cities):
        failed.append("city")

    salary = job.salary
    if (
        filters.min_salary is not None
        and salary.max is not None
        and salary.currency is not None
        and salary.currency.casefold() == filters.min_salary_currency.casefold()
        and salary.max < filters.min_salary
    ):
        failed.append("salary")

    return failed
