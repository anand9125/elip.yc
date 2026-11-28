"""Fixtures for the match engine: seeded data, fixture-backed sources, a fake judge."""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.llm import Message
from app.matching.judge import PURPOSE
from app.matching.sources import use_sources
from tests.matching.fixture_sources import FixtureSources


@pytest.fixture
async def seeded(db: AsyncSession) -> AsyncIterator[AsyncSession]:
    """The 300 fixture jobs and 12 fixture people, loaded the way `make seed` loads them."""
    from scripts.seed import seed

    await seed()
    return db


@pytest.fixture
def sources() -> Iterator[FixtureSources]:
    fixture = FixtureSources()
    with use_sources(fixture):
        yield fixture


def _section(content: str, name: str) -> str:
    match = re.search(rf"## {name}[^\n]*\n(.*?)(?=\n## |\Z)", content, re.S)
    return match.group(1) if match else ""


def fake_judge(messages: list[Message], *, status: str = "kept") -> dict[str, Any]:
    """A judge reply whose quotes really are in the prompt: it keeps everything."""
    content = messages[-1]["content"]
    profile_line = _section(content, "Profile").strip().splitlines()[0]
    job_line = _section(content, "Job").strip().splitlines()[0]
    rule = re.search(r'— "([^"]+)"', _section(content, "Rules"))
    reasons = [{"claim": "Your background", "source": "profile", "quote": profile_line[:60]}]
    if rule:
        reasons.append(
            {"claim": "What you asked for", "source": "preference", "quote": rule[1][:40]}
        )
    reasons.append({"claim": "Invented", "source": "profile", "quote": "won a Nobel prize in 2019"})
    return {
        "status": status,
        "label": "fit" if status == "kept" else None,
        "headline_reason": "Looks like a fit.",
        "reasons": reasons,
        "gaps": [
            {"claim": "The role", "quote": job_line.removeprefix("Title: ")[:50]},
            {"claim": "Invented gap", "quote": "ten years of COBOL on mainframes"},
        ],
        "to_check": [],
        "appeal": "Interesting work." if status == "kept" else None,
        "ruled_out_reason": None if status == "kept" else "not a fit",
        "broken_rule": None,
    }


@pytest.fixture
def judge_keeps_all() -> None:
    llm.fake_llm.on_structured(PURPOSE, fake_judge)


def judge_calls() -> int:
    return sum(1 for r in llm.fake_llm.requests if r.purpose == PURPOSE)


async def profile_id_for(session: AsyncSession, email: str) -> uuid.UUID:
    from app.core.auth_models import User
    from app.people.models import Profile

    pid = await session.scalar(
        select(Profile.id).join(User, User.id == Profile.user_id).where(User.email == email)
    )
    assert pid is not None, email
    return pid
