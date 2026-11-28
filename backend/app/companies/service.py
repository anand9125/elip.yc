"""The public interface of the `companies` module.

Other modules call functions in this file and nothing else in this package.
Phase 1 needs only two reads: an organization's domain (for employer blocks)
and the organization behind a public company (for job-to-people matching).
"""

from __future__ import annotations

import uuid

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.models import Organization


def organization_domain_expr(organization_id: uuid.UUID) -> ColumnElement[str | None]:
    """The organization's lower-case domain as a scalar SQL subquery.

    For queries that filter on it in the database (``people.privacy``).
    """
    return (
        select(func.lower(Organization.domain))
        .where(Organization.id == organization_id)
        .scalar_subquery()
    )


def organization_exists_expr(organization_id: uuid.UUID) -> ColumnElement[bool]:
    """True in SQL when the organization exists."""
    return select(Organization.id).where(Organization.id == organization_id).exists()


async def get_organization_domain(session: AsyncSession, organization_id: uuid.UUID) -> str | None:
    """The organization's domain, lower case, or None (no domain, or no such organization)."""
    domain = await session.scalar(
        select(Organization.domain).where(Organization.id == organization_id)
    )
    return domain.lower() if domain else None


async def organization_for_company(
    session: AsyncSession, company_id: uuid.UUID
) -> uuid.UUID | None:
    """The organization that claimed this public company, or None when none has."""
    return await session.scalar(
        select(Organization.id)
        .where(Organization.company_id == company_id)
        .order_by(Organization.created_at, Organization.id)
        .limit(1)
    )
