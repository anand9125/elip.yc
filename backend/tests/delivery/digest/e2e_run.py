"""One end-to-end digest on the seeded development database, console email, fake judge.

    LLM_PROVIDER=fake EMBEDDING_PROVIDER=fake uv run python -m tests.delivery.digest.e2e_run asha.rao@example.com

Uses the real match engine over the fixture-backed sources (as P1-S6's
``real_runs`` does) with a judge that keeps every job it sees, then prints
the email the console sender received.
"""

# ruff: noqa: T201
from __future__ import annotations

import asyncio
import os
import sys
from datetime import UTC, datetime

from app import llm
from app.core.db import dispose_engine, session_scope
from app.core.email import ConsoleEmailSender
from app.delivery.digest.runner import run_digest
from app.matching.judge import PURPOSE
from app.matching.sources import use_sources
from tests.matching.conftest import fake_judge, profile_id_for
from tests.matching.fixture_sources import FixtureSources


async def main(email: str) -> None:
    assert os.environ.get("LLM_PROVIDER") == "fake", "run this on the fake provider"
    llm.fake_llm.on_structured(PURPOSE, fake_judge)
    sender = ConsoleEmailSender(default_sender="digest@elip-yc.local")
    try:
        async with session_scope() as session:
            pid = await profile_id_for(session, email)
        with use_sources(FixtureSources()):
            out = await run_digest(pid, datetime.now(UTC).date(), sender=sender)
        print(f"status: {out.status}  matches: {len(out.match_ids)}  emailed: {out.emailed}")
        for m in sender.sent:
            print(f"To: {m.to}\nSubject: {m.subject}")
            for k, v in m.headers.items():
                print(f"{k}: {v}")
            print()
            print(m.text)
    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "asha.rao@example.com"))
