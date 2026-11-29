"""Per-person and per-organization limits on the paid actions (L3).

Every action here makes model calls. Without a limit one account could spend
the shared budget in an afternoon; the global budget guard in
``app.llm.budget`` stays the last line, and would then stop everyone.

Usage::

    await quotas.spend(session, "chat_turn", user_id=user.id)
    await quotas.spend(session, "role_publish", organization_id=member.organization_id)

``spend`` counts the action's rows in the window, answers 429 with the
action's own message (code ``quota_<action>``) when the limit is reached, and
otherwise records one row in ``usage_events`` in the caller's transaction.
A request that fails afterwards rolls the row back with everything else.

The limits come from settings (``QUOTA_<ACTION>``, a count per day).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import ForeignKey, Index, String, Uuid, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import get_settings
from app.core.db import Base
from app.core.errors import RateLimitedError


class UsageEvent(Base):
    """One paid action by a person or an organization. Ids only, no content."""

    __tablename__ = "usage_events"
    __table_args__ = (
        Index("ix_usage_events_user_action", "user_id", "action", "created_at"),
        Index("ix_usage_events_org_action", "organization_id", "action", "created_at"),
    )

    action: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE")
    )
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE")
    )


@dataclass(frozen=True)
class Quota:
    scope: str  # "user" | "organization"
    message: str


QUOTAS: dict[str, Quota] = {
    "match_run": Quota("user", "You have refreshed your matches a lot today. Try again tomorrow."),
    "chat_turn": Quota("user", "You have sent a lot of messages today. Try again tomorrow."),
    "company_chat_turn": Quota(
        "organization", "Your team has sent a lot of messages today. Try again tomorrow."
    ),
    "tailoring_draft": Quota(
        "user", "You have asked for a lot of tailored resumes today. Try again tomorrow."
    ),
    "resume_upload": Quota("user", "You have uploaded a lot of resumes today. Try again tomorrow."),
    "role_create": Quota(
        "organization", "Your team has created a lot of roles today. Try again tomorrow."
    ),
    "role_publish": Quota(
        "organization", "Your team has published a lot of roles today. Try again tomorrow."
    ),
    "shortlist_refresh": Quota(
        "organization", "Your team has refreshed shortlists a lot today. Try again tomorrow."
    ),
}

WINDOW = timedelta(days=1)


def limit_for(action: str) -> int:
    return int(getattr(get_settings(), f"quota_{action}"))


async def used(
    session: AsyncSession,
    action: str,
    *,
    user_id: uuid.UUID | None = None,
    organization_id: uuid.UUID | None = None,
) -> int:
    since = datetime.now(UTC) - WINDOW
    query = select(func.count()).where(UsageEvent.action == action, UsageEvent.created_at > since)
    if QUOTAS[action].scope == "user":
        query = query.where(UsageEvent.user_id == user_id)
    else:
        query = query.where(UsageEvent.organization_id == organization_id)
    return int(await session.scalar(query) or 0)


async def spend(
    session: AsyncSession,
    action: str,
    *,
    user_id: uuid.UUID | None = None,
    organization_id: uuid.UUID | None = None,
) -> None:
    """Record one ``action``; 429 ``quota_<action>`` when the day's limit is reached."""
    quota = QUOTAS[action]
    if quota.scope == "user" and user_id is None:
        raise ValueError(f"{action} is limited per person: pass user_id")
    if quota.scope == "organization" and organization_id is None:
        raise ValueError(f"{action} is limited per organization: pass organization_id")
    limit = limit_for(action)
    if await used(session, action, user_id=user_id, organization_id=organization_id) >= limit:
        raise RateLimitedError(
            quota.message,
            code=f"quota_{action}",
            details={"limit": limit, "window_hours": int(WINDOW.total_seconds() // 3600)},
        )
    session.add(UsageEvent(action=action, user_id=user_id, organization_id=organization_id))
    await session.flush()
