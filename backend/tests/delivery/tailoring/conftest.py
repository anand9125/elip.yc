"""Seeded data for the tailoring tests."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture
async def seeded(db: AsyncSession) -> AsyncSession:
    """The 300 fixture jobs and 12 fixture people, loaded the way `make seed` loads them."""
    from scripts.seed import seed

    await seed()
    return db
