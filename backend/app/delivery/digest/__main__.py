"""Digest operations.

python -m app.delivery.digest run <profile id | email> [--date YYYY-MM-DD] [--no-matching]
python -m app.delivery.digest counts [--date YYYY-MM-DD]
python -m app.delivery.digest tick
"""

# ruff: noqa: T201
from __future__ import annotations

import argparse
import asyncio
import json
import uuid
from datetime import UTC, date, datetime

from sqlalchemy import func, select

from app.core.auth_models import User
from app.core.config import get_settings
from app.core.db import dispose_engine, session_scope
from app.core.logging import configure_logging
from app.delivery.digest import runner, tasks
from app.delivery.models import Digest
from app.people import service as people_service


async def _profile_id(who: str) -> uuid.UUID:
    try:
        return uuid.UUID(who)
    except ValueError:
        pass
    async with session_scope() as session:
        user_id = await session.scalar(select(User.id).where(func.lower(User.email) == who.lower()))
        profile = (
            None if user_id is None else await people_service.get_profile_for_user(session, user_id)
        )
    if profile is None:
        raise SystemExit(f"no profile for {who}")
    return profile.id


async def run(who: str, day: date | None, matching: bool) -> None:
    outcome = await runner.run_digest(await _profile_id(who), day, run_matching=matching)
    print(
        json.dumps(
            {
                "digest_id": str(outcome.digest_id) if outcome.digest_id else None,
                "status": outcome.status.value if outcome.status else "disabled",
                "matches": [str(i) for i in outcome.match_ids],
                "emailed": outcome.emailed,
            }
        )
    )


async def counts(day: date) -> None:
    async with session_scope() as session:
        rows = (
            await session.execute(
                select(Digest.status, func.count())
                .where(Digest.digest_date == day)
                .group_by(Digest.status)
                .order_by(Digest.status)
            )
        ).all()
    result = {"sent": 0, "empty": 0, "failed": 0} | dict(rows)
    print(json.dumps({"date": day.isoformat(), **result, "total": sum(result.values())}))


async def _main(args: argparse.Namespace) -> None:
    try:
        if args.command == "run":
            await run(args.who, args.date, not args.no_matching)
        elif args.command == "counts":
            await counts(args.date or datetime.now(UTC).date())
        else:
            print(json.dumps({"enqueued": await tasks.run_tick()}))
    finally:
        await dispose_engine()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.delivery.digest")
    sub = parser.add_subparsers(dest="command", required=True)
    p_run = sub.add_parser("run", help="run one person's digest now")
    p_run.add_argument("who", help="profile id or the user's email")
    p_run.add_argument("--date", type=date.fromisoformat, default=None)
    p_run.add_argument("--no-matching", action="store_true", help="skip the matching run")
    p_counts = sub.add_parser("counts", help="digests for a date by status")
    p_counts.add_argument("--date", type=date.fromisoformat, default=None)
    sub.add_parser("tick", help="run one scheduler pass now")
    configure_logging(get_settings().log_level, "text")
    asyncio.run(_main(parser.parse_args()))


if __name__ == "__main__":
    main()
