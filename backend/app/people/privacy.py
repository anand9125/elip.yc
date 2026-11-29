"""Visibility and employer blocks: what a company may see of a person.

A profile is shown to a company only when it is ``visible`` and has no
employer block on the company's domain (or a parent of it: a block on
``acme.com`` also hides the profile from ``eu.acme.com``). Both checks are
SQL expressions so the single read and the search apply exactly the same rule.
"""

from __future__ import annotations

import re
import uuid

from sqlalchemy import ColumnElement, and_, delete, exists, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import CompanyProfileView, ProfileRecord, ProfileVisibility
from app.core.errors import BadRequestError, NotFoundError
from app.people.models import EmployerBlock, Profile

_DOMAIN = re.compile(r"^(?=.{3,255}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def normalise_domain(value: str) -> str:
    """``https://www.Acme.com/jobs`` -> ``acme.com``. Raises on anything else."""
    domain = value.strip().lower()
    domain = re.sub(r"^[a-z][a-z0-9+.-]*://", "", domain)
    domain = domain.split("/")[0].split("?")[0].split("#")[0].split("@")[-1].split(":")[0]
    domain = domain.removeprefix("www.").rstrip(".")
    if not _DOMAIN.match(domain):
        raise BadRequestError("That is not a company domain, e.g. acme.com.", code="bad_domain")
    return domain


def organization_domain(organization_id: uuid.UUID) -> ColumnElement[str | None]:
    """The organization's domain as a scalar subquery, from ``companies.service``."""
    from app.companies import service as companies  # lazy: breaks an import cycle

    return companies.organization_domain_expr(organization_id)


def visible_to(organization_id: uuid.UUID) -> ColumnElement[bool]:
    """True for profiles the organization may see. Use in every company-side query."""
    from app.companies import service as companies  # lazy: breaks an import cycle

    domain = organization_domain(organization_id)
    blocked = exists().where(
        EmployerBlock.profile_id == Profile.id,
        domain.is_not(None),
        or_(
            EmployerBlock.company_domain == domain,
            domain.like(literal("%.").concat(EmployerBlock.company_domain)),
        ),
    )
    org_exists = companies.organization_exists_expr(organization_id)
    # P3-S1: a member's own profile is never shown to their own organization.
    own_member = companies.is_member_expr(organization_id, Profile.user_id)
    return and_(
        Profile.visibility == ProfileVisibility.VISIBLE.value, org_exists, ~blocked, ~own_member
    )


def company_view(record: ProfileRecord) -> CompanyProfileView:
    """Copy only the fields a company may see. Contact details are not copied."""
    return CompanyProfileView(
        id=record.id,
        headline=record.headline,
        summary=record.summary,
        years_experience=record.years_experience,
        seniority=record.seniority,
        current_title=record.current_title,
        current_company=record.current_company,
        location=record.location,
        country=record.country,
        work_authorization=record.work_authorization,
        experiences=record.experiences,
        education=record.education,
        skills=record.skills,
    )


async def set_visibility(
    session: AsyncSession, profile_id: uuid.UUID, visibility: ProfileVisibility
) -> None:
    from app.companies import service as companies  # lazy: breaks an import cycle

    row = await session.get(Profile, profile_id)
    if row is None:
        raise NotFoundError("Profile not found.")
    row.visibility = visibility.value
    await session.flush()
    # P3-S8: open introduction requests the companies can no longer see are withdrawn now.
    await companies.withdraw_introductions_for_profile(session, profile_id)


async def add_block(session: AsyncSession, profile_id: uuid.UUID, domain: str) -> str:
    from app.companies import service as companies  # lazy: breaks an import cycle

    domain = normalise_domain(domain)
    exists_already = await session.scalar(
        select(EmployerBlock.id).where(
            EmployerBlock.profile_id == profile_id, EmployerBlock.company_domain == domain
        )
    )
    if exists_already is None:
        session.add(EmployerBlock(profile_id=profile_id, company_domain=domain))
        await session.flush()
        await companies.withdraw_introductions_for_profile(session, profile_id)  # P3-S8
    return domain


async def remove_block(session: AsyncSession, profile_id: uuid.UUID, domain: str) -> None:
    domain = normalise_domain(domain)
    result = await session.execute(
        delete(EmployerBlock).where(
            EmployerBlock.profile_id == profile_id, EmployerBlock.company_domain == domain
        )
    )
    if not getattr(result, "rowcount", 0):
        raise NotFoundError("No block on that domain.")


async def list_blocks(session: AsyncSession, profile_id: uuid.UUID) -> list[str]:
    return list(
        await session.scalars(
            select(EmployerBlock.company_domain)
            .where(EmployerBlock.profile_id == profile_id)
            .order_by(EmployerBlock.company_domain)
        )
    )
