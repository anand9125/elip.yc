"""Reads of the ``users`` table for other modules (the core's service functions)."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_models import User


async def get_user_email(session: AsyncSession, user_id: uuid.UUID) -> str | None:
    """The account's sign-in email, or None when there is no such user."""
    return await session.scalar(select(User.email).where(User.id == user_id))


async def find_user_id_by_email(session: AsyncSession, email: str) -> uuid.UUID | None:
    """The user with this email (any case), or None."""
    return await session.scalar(select(User.id).where(func.lower(User.email) == email.lower()))


async def set_name_if_missing(session: AsyncSession, user_id: uuid.UUID, name: str | None) -> None:
    """Give the account a name (from the person's saved profile) when it has none yet."""
    name = (name or "").strip()
    if not name:
        return
    user = await session.get(User, user_id)
    if user is not None and not user.name:
        user.name = name[:200]
