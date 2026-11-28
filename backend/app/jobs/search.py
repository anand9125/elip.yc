"""SQL for job search: filters, the two ranking legs, and their fusion."""

from __future__ import annotations

from typing import Any

from sqlalchemy import ColumnElement, Select, and_, exists, func, or_, select
from sqlalchemy.dialects.postgresql import array

from app.contracts import JobSearchFilters
from app.jobs.models import Company, Job

RRF_K = 60
LEG_DEPTH = 200  # candidates taken from each leg before fusion
MAX_LIMIT = 500


def _values(items: list[Any]) -> list[str]:
    return [str(getattr(i, "value", i)) for i in items]


def _include(column: Any, values: list[Any], include_unknown: bool) -> ColumnElement[bool]:
    allowed = column.in_(_values(values))
    return or_(allowed, column.is_(None)) if include_unknown else allowed


def _exclude(column: Any, values: list[Any]) -> ColumnElement[bool]:
    return or_(column.is_(None), column.not_in(_values(values)))


def _city_match(cities: list[str]) -> ColumnElement[bool]:
    """Case-insensitive: any listed city appears in any of the job's locations."""
    places = func.lower(func.array_to_string(Job.locations, " | "))
    patterns = [f"%{c.strip().lower()}%" for c in cities if c.strip()]
    return or_(*(places.like(p) for p in patterns))


def filter_clauses(filters: JobSearchFilters) -> list[ColumnElement[bool]]:
    """Every field of ``JobSearchFilters`` as a WHERE clause on ``jobs`` (and ``companies``)."""
    f = filters
    unknown = f.include_unknown
    clauses: list[ColumnElement[bool]] = [Job.duplicate_of.is_(None)]
    if f.open_only:
        clauses.append(Job.closed_at.is_(None))
    if f.origin is not None:
        clauses.append(Job.origin == f.origin.value)

    if f.countries:
        overlap = Job.country_codes.overlap(array(list(f.countries)))
        no_codes = func.cardinality(Job.country_codes) == 0
        clauses.append(or_(overlap, no_codes) if unknown else overlap)
    if f.exclude_countries:
        # A job anywhere outside the excluded countries still passes.
        clauses.append(
            or_(
                func.cardinality(Job.country_codes) == 0,
                ~Job.country_codes.contained_by(array(list(f.exclude_countries))),
            )
        )
    if f.cities:
        match = _city_match(f.cities)
        no_places = func.cardinality(Job.locations) == 0
        clauses.append(or_(match, no_places) if unknown else match)
    if f.exclude_cities:
        clauses.append(~_city_match(f.exclude_cities))

    for include, exclude, column in (
        (f.work_modes, f.exclude_work_modes, Job.work_mode),
        (f.seniorities, f.exclude_seniorities, Job.seniority),
        (f.employment_types, [], Job.employment_type),
        (f.role_types, f.exclude_role_types, Job.role_type),
        (f.industries, f.exclude_industries, Job.industry),
    ):
        if include:
            clauses.append(_include(column, include, unknown))
        if exclude:
            clauses.append(_exclude(column, exclude))

    if f.company_sizes or f.exclude_company_sizes or f.exclude_company_domains:
        company = select(Company.id).where(Company.id == Job.company_id)
        conds: list[ColumnElement[bool]] = []
        if f.company_sizes:
            conds.append(_include(Company.size, f.company_sizes, unknown))
        if f.exclude_company_sizes:
            conds.append(_exclude(Company.size, f.exclude_company_sizes))
        if f.exclude_company_domains:
            domains = [d.strip().lower() for d in f.exclude_company_domains if d.strip()]
            conds.append(or_(Company.domain.is_(None), Company.domain.not_in(domains)))
        clauses.append(exists(company.where(*conds)))
    if f.exclude_company_ids:
        clauses.append(Job.company_id.not_in(f.exclude_company_ids))
    if f.exclude_job_ids:
        clauses.append(Job.id.not_in(f.exclude_job_ids))

    if f.salary_min is not None or f.salary_max is not None:
        clauses.append(_salary_clause(f))
    if f.first_seen_after is not None:
        clauses.append(Job.first_seen > f.first_seen_after)
    return clauses


def _salary_clause(f: JobSearchFilters) -> ColumnElement[bool]:
    """Compare in the filter's currency. A job with no salary, or another currency, is unknown."""
    top = func.coalesce(Job.salary_max, Job.salary_min)
    bottom = func.coalesce(Job.salary_min, Job.salary_max)
    known = and_(Job.salary_currency.is_not(None), top.is_not(None))
    if f.salary_currency is not None:
        known = and_(known, Job.salary_currency == f.salary_currency)
    passes: list[ColumnElement[bool]] = []
    if f.salary_min is not None:
        passes.append(top >= f.salary_min)
    if f.salary_max is not None:
        passes.append(bottom <= f.salary_max)
    matched = and_(known, *passes)
    return or_(matched, ~known) if f.include_unknown else matched


def text_leg(query: str, where: list[ColumnElement[bool]], depth: int) -> Select[Any]:
    tsquery = func.websearch_to_tsquery("english", query)
    rank = func.ts_rank_cd(Job.search_vector, tsquery, 32)
    return (
        select(Job.id.label("id"), rank.label("score"))
        .where(*where, Job.search_vector.op("@@")(tsquery))
        .order_by(rank.desc(), Job.id)
        .limit(depth)
    )


def vector_leg(
    embedding: list[float], model: str, version: str, where: list[ColumnElement[bool]], depth: int
) -> Select[Any]:
    distance = Job.embedding.cosine_distance(embedding)
    return (
        select(Job.id.label("id"), (1 - distance).label("score"))
        .where(
            *where,
            Job.embedding.is_not(None),
            Job.embedding_model == model,
            Job.embedding_version == version,
        )
        .order_by(distance)
        .limit(depth)
    )


def fuse(
    legs: dict[str, list[tuple[Any, float]]], k: int = RRF_K
) -> list[tuple[Any, float, dict[str, float]]]:
    """Reciprocal rank fusion: score = sum of 1 / (k + rank) over the legs a job is in."""
    fused: dict[Any, float] = {}
    raw: dict[Any, dict[str, float]] = {}
    for name, rows in legs.items():
        for rank, (job_id, score) in enumerate(rows, start=1):
            fused[job_id] = fused.get(job_id, 0.0) + 1.0 / (k + rank)
            raw.setdefault(job_id, {})[name] = float(score)
    order = sorted(fused, key=lambda i: (-fused[i], str(i)))
    return [(i, fused[i], raw[i]) for i in order]


__all__ = ["LEG_DEPTH", "MAX_LIMIT", "filter_clauses", "fuse", "text_leg", "vector_leg"]
