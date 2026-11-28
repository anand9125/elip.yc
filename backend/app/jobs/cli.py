"""Command line for the jobs module.

uv run python -m app.jobs.cli boards discover "Monzo"
uv run python -m app.jobs.cli boards add greenhouse monzo --name Monzo [--domain monzo.com]
uv run python -m app.jobs.cli boards sync
uv run python -m app.jobs.cli refresh [--no-enrich] [--no-embed] [--only greenhouse:stripe]
uv run python -m app.jobs.cli embed-backfill [--limit 300] [--batch 32] [--order spread] [--scope india-or-remote]
uv run python -m app.jobs.cli stats
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from typing import Any

from sqlalchemy import func, select

from app.core.db import dispose_engine, session_scope
from app.core.logging import configure_logging
from app.jobs import boards, embedding, ingest
from app.jobs.models import Job, JobSource
from app.jobs.settings import get_jobs_settings


def out(*parts: object) -> None:
    sys.stdout.write(" ".join(str(p) for p in parts) + "\n")


async def _discover(name: str, tokens: list[str] | None) -> int:
    found = await boards.discover(name, tokens=tokens or None)
    if not found:
        out(
            f"no board found for {name!r} (tried {', '.join(tokens or boards.token_candidates(name))})"
        )
        return 1
    for item in found:
        out(f"{item.source:<11} {item.token:<32} {item.open_jobs:>5} open jobs")
    return 0


async def _add(args: argparse.Namespace) -> int:
    board = boards.Board(
        source=args.source,
        token=args.token,
        name=args.name,
        domain=args.domain,
        industry=args.industry,
        size=args.size,
    )
    if not args.no_check:
        found = await boards.discover(args.name, tokens=[args.token])
        if not any(f.source == args.source for f in found):
            out(f"{args.source}:{args.token} does not answer; not added (use --no-check to force)")
            return 1
    added = boards.add_board(board)
    out("added" if added else "already in the list", f"{board.source}:{board.token}")
    if added and args.sync:
        async with session_scope() as session:
            out(await boards.sync_boards(session))
    return 0


async def _sync() -> int:
    async with session_scope() as session:
        out(await boards.sync_boards(session))
    return 0


async def _refresh(args: argparse.Namespace) -> int:
    settings = get_jobs_settings()
    options = ingest.RefreshOptions(
        enrich=not args.no_enrich,
        embed=not args.no_embed and settings.embed_on_ingest,
        enrich_concurrency=args.enrich_concurrency or settings.enrich_concurrency,
    )
    started = time.perf_counter()
    async with session_scope() as session:
        await boards.sync_boards(session)
    results = await ingest.refresh_all(
        options=options, board_concurrency=args.concurrency, only=args.only
    )
    totals: dict[str, Any] = {"boards": len(results), "failed": sum(1 for r in results if r.error)}
    for key in ("fetched", "new", "changed", "reopened", "closed", "duplicates", "enriched",
                "enrich_failed", "embedded"):  # fmt: skip
        totals[key] = sum(getattr(r, key) for r in results)
    totals["seconds"] = round(time.perf_counter() - started, 1)
    for r in results:
        if r.error:
            out(f"FAILED {r.board}: {r.error[:160]}")
    out(json.dumps(totals))
    return 0


async def _backfill(args: argparse.Namespace) -> int:
    async with session_scope() as session:
        result = await embedding.backfill(
            session, limit=args.limit, batch=args.batch, order=args.order, scope=args.scope
        )
    out(
        json.dumps(
            {
                "embedded": result.embedded,
                "batches": result.batches,
                "remaining": result.remaining,
                "seconds": round(result.seconds, 1),
                "jobs_per_minute": round(result.per_minute, 1),
                "stopped": result.stopped,
            }
        )
    )
    return 0 if result.stopped is None else 1


async def _stats() -> int:
    async with session_scope() as session:
        open_jobs = (
            select(JobSource.kind, func.count(Job.id), func.count(func.distinct(Job.company_id)))
            .join(JobSource, JobSource.id == Job.source_id)
            .where(Job.closed_at.is_(None), Job.duplicate_of.is_(None))
            .group_by(JobSource.kind)
        )
        for kind, jobs, companies in (await session.execute(open_jobs)).all():
            out(f"{kind:<11} {jobs:>7} open jobs  {companies:>4} companies")
        total = await session.scalar(
            select(func.count(Job.id)).where(Job.closed_at.is_(None), Job.duplicate_of.is_(None))
        )
        n_companies = await session.scalar(
            select(func.count(func.distinct(Job.company_id))).where(
                Job.closed_at.is_(None), Job.duplicate_of.is_(None)
            )
        )
        dups = await session.scalar(
            select(func.count(Job.id)).where(Job.closed_at.is_(None), Job.duplicate_of.is_not(None))
        )
        out(
            f"total       {total:>7} open jobs  {n_companies:>4} companies  ({dups} duplicates hidden)"
        )
        out(f"missing a current vector: {await embedding.count_missing(session)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.jobs.cli", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    sub = parser.add_subparsers(dest="command", required=True)

    b = sub.add_parser("boards").add_subparsers(dest="action", required=True)
    d = b.add_parser("discover", help="which sources have a board for a company")
    d.add_argument("name")
    d.add_argument("--token", action="append", help="try this token instead of guessing")
    a = b.add_parser("add", help="add a board to the seed list")
    a.add_argument("source", choices=["greenhouse", "lever", "ashby"])
    a.add_argument("token")
    a.add_argument("--name", required=True)
    a.add_argument("--domain")
    a.add_argument("--industry")
    a.add_argument("--size")
    a.add_argument("--no-check", action="store_true")
    a.add_argument("--sync", action="store_true", help="also create its job_sources row")
    b.add_parser("sync", help="create companies and job_sources rows for the seed list")

    r = sub.add_parser("refresh", help="fetch every board, upsert, close, enrich, embed")
    r.add_argument("--no-enrich", action="store_true")
    r.add_argument("--no-embed", action="store_true")
    r.add_argument("--only", action="append", help="source:token; may repeat")
    r.add_argument("--concurrency", type=int, default=None, help="boards at once")
    r.add_argument("--enrich-concurrency", type=int, default=None)

    e = sub.add_parser("embed-backfill", help="embed open jobs with no current vector")
    e.add_argument("--limit", type=int, default=None)
    e.add_argument("--batch", type=int, default=None)
    e.add_argument("--order", choices=["id", "spread"], default="id")
    e.add_argument("--scope", choices=list(embedding.SCOPES), default="all")

    sub.add_parser("stats", help="open jobs per source")

    args = parser.parse_args(argv)
    configure_logging("INFO", "text")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    async def run() -> int:
        try:
            if args.command == "boards":
                if args.action == "discover":
                    return await _discover(args.name, args.token)
                if args.action == "add":
                    return await _add(args)
                return await _sync()
            if args.command == "refresh":
                return await _refresh(args)
            if args.command == "embed-backfill":
                return await _backfill(args)
            return await _stats()
        finally:
            await dispose_engine()

    return asyncio.run(run())


if __name__ == "__main__":
    raise SystemExit(main())
