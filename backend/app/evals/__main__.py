"""Eval command line.

    uv run python -m app.evals run match                   # the configured target (stub if missing)
    uv run python -m app.evals run match --fake --limit 5  # fake LLM provider, first 5 cases
    uv run python -m app.evals run match --cases a,b --tag dealbreaker
    uv run python -m app.evals run match --dataset-version v1  # an older golden set
    uv run python -m app.evals run match --target app.evals.baseline_judge:judge_pair
    uv run python -m app.evals run all
    uv run python -m app.evals compare <run A> <run B>     # or: compare --last match
    uv run python -m app.evals list

``run`` exits 1 when a threshold fails and 2 on an error.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import uuid

from app.core.db import dispose_engine
from app.evals.report import compare, format_comparison, format_summary, latest_runs
from app.evals.runner import run_suite
from app.evals.suite import list_suites, load_suite


def _out(text: str) -> None:
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def _csv(value: str | None) -> list[str] | None:
    return [v.strip() for v in value.split(",") if v.strip()] if value else None


async def _run(args: argparse.Namespace) -> int:
    names = list_suites() if args.suite == "all" else [args.suite]
    worst = 0
    for name in names:
        summary = await run_suite(
            name,
            ids=_csv(args.cases),
            tags=_csv(args.tag),
            limit=args.limit,
            target=args.target,
            use_stub=args.stub,
            fake=args.fake,
            use_cache=args.cache,
            concurrency=args.concurrency,
            skip_scorers=_csv(args.skip_scorers),
            dataset_version=args.dataset_version,
        )
        _out(format_summary(summary))
        _out("")
        worst = max(worst, 0 if summary.passed else 1)
        if args.compare_previous:
            runs = await latest_runs(name, 2)
            if len(runs) == 2:
                _out(format_comparison(await compare(runs[1].id, runs[0].id)))
                _out("")
    return worst


async def _compare(args: argparse.Namespace) -> int:
    if args.last:
        runs = await latest_runs(args.last, 2)
        if len(runs) < 2:
            _out(f"suite {args.last} has fewer than two finished runs")
            return 2
        a, b = runs[1].id, runs[0].id
    else:
        if not (args.a and args.b):
            _out("give two run ids, or --last <suite>")
            return 2
        a, b = uuid.UUID(args.a), uuid.UUID(args.b)
    _out(format_comparison(await compare(a, b)))
    return 0


def _list() -> int:
    for name in list_suites():
        suite = load_suite(name)
        _out(f"{name:16} dataset {suite.dataset}@{suite.dataset_version}  target {suite.target}")
    return 0


async def _main(args: argparse.Namespace) -> int:
    try:
        if args.command == "run":
            return await _run(args)
        if args.command == "compare":
            return await _compare(args)
        return _list()
    finally:
        await dispose_engine()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.evals")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run a suite (or 'all')")
    run.add_argument("suite")
    run.add_argument("--cases", help="comma list of case ids")
    run.add_argument("--tag", help="comma list of tags; a case with any of them runs")
    run.add_argument("--limit", type=int, help="first N cases")
    run.add_argument("--target", help="module:function to run instead of the configured target")
    run.add_argument("--stub", action="store_true", help="run the suite's stub target")
    run.add_argument("--fake", action="store_true", help="use the fake LLM provider")
    cache = run.add_mutually_exclusive_group()
    cache.add_argument(
        "--cache", dest="cache", action="store_true", default=None, help="response cache on"
    )
    cache.add_argument("--no-cache", dest="cache", action="store_false", help="response cache off")
    run.add_argument("--concurrency", type=int)
    run.add_argument("--skip-scorers", help="comma list of scorer names to leave out")
    run.add_argument(
        "--dataset-version", help="run this version of the suite's dataset (default: the suite's)"
    )
    run.add_argument("--compare-previous", action="store_true", help="compare with the run before")
    cmp_ = sub.add_parser("compare", help="compare two runs")
    cmp_.add_argument("a", nargs="?")
    cmp_.add_argument("b", nargs="?")
    cmp_.add_argument("--last", metavar="SUITE", help="the two latest runs of a suite")
    sub.add_parser("list", help="list suites")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    try:
        code = asyncio.run(_main(args))
    except Exception as exc:
        _out(f"error: {type(exc).__name__}: {exc}")
        code = 2
    sys.exit(code)


if __name__ == "__main__":
    main()
