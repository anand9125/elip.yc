"""The public interface of the `companies` module.

Other modules call functions in this file and nothing else in this package.
Phase 1 needs only two reads: an organization's domain (for employer blocks)
and the organization behind a public company (for job-to-people matching).
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import ColumnElement, Uuid, any_, delete, func, literal, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.models import Hire, Introduction, Organization, OrgMember, Role, Shortlist
from app.companies.orgs import service as orgs_service  # P3-S1
from app.companies.orgs.service import is_member_expr  # P3-S1: re-export for people.privacy
from app.core import userdata

__all__ = [
    "delete_for_user",
    "export_for_user",
    "get_organization_domain",
    "is_member_expr",
    "organization_domain_expr",
    "organization_exists_expr",
    "organization_for_company",
]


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


# --- export and delete (B37) --------------------------------------------------------


async def _profile_ids(session: AsyncSession, user_id: uuid.UUID) -> list[uuid.UUID]:
    from app.people import service as people_service

    return await people_service.profile_ids_for_user(session, user_id)


async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """``organizations`` (memberships), ``introductions`` and ``hires`` about the person."""
    pids = await _profile_ids(session, user_id)
    intro_ids = select(Introduction.id).where(Introduction.profile_id.in_(pids))
    from app.companies.roles import service as roles_service  # P3-S2

    return {
        **await roles_service.export_for_user(session, user_id),  # P3-S2
        **await orgs_service.export_for_user(session, user_id),  # P3-S1: invitations
        "organizations": await userdata.rows(
            session, select(OrgMember).where(OrgMember.user_id == user_id)
        ),
        "introductions": await userdata.rows(
            session, select(Introduction).where(Introduction.profile_id.in_(pids))
        ),
        "hires": await userdata.rows(
            session, select(Hire).where(Hire.introduction_id.in_(intro_ids))
        ),
    }


async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
    """Delete memberships, introductions and hires about the person, and take the
    person's matches out of every shortlist. Roles they created stay with the
    company and lose their author. (Whether a hire survives anonymised is B36.)"""
    from app.companies.roles import service as roles_service  # P3-S2
    from app.matching import service as matching_service

    out = userdata.Deletion()
    out.add(await roles_service.delete_for_user(session, user_id))  # P3-S2
    # P3-S1: invitations; close organizations this person is the last owner of.
    out.add(await orgs_service.delete_for_user(session, user_id))
    pids = await _profile_ids(session, user_id)
    if pids:
        for mid in await matching_service.match_ids_for_profiles(session, pids):
            await session.execute(
                update(Shortlist)
                .where(literal(mid, Uuid) == any_(Shortlist.entries))
                .values(entries=func.array_remove(Shortlist.entries, mid))
            )
        intro_ids = select(Introduction.id).where(Introduction.profile_id.in_(pids))
        out.entity_ids += list(await session.scalars(intro_ids))
        # Hires point at introductions with RESTRICT.
        await session.execute(delete(Hire).where(Hire.introduction_id.in_(intro_ids)))
        await session.execute(delete(Introduction).where(Introduction.profile_id.in_(pids)))
    await session.execute(
        update(Introduction).where(Introduction.requested_by == user_id).values(requested_by=None)
    )
    await session.execute(update(Role).where(Role.created_by == user_id).values(created_by=None))
    await session.execute(delete(OrgMember).where(OrgMember.user_id == user_id))
    return out
