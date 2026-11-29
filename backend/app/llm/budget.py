"""The shared OpenAI spend ledger and the hard budget (decisions A18, B31).

One table, ``spend``, in its own database (``elip_budget``, or
``elip_budget_test`` under tests) on the shared Postgres, so every session and
every session database adds to the same total. The gateway:

* calls :func:`check` before every real paid call (chat, structured, OpenAI
  embedding). It raises ``BudgetExceededError`` when the ledger total is at or
  above ``LLM_HARD_BUDGET_USD`` (default 45), and also when the ledger cannot
  be reached: the guard fails closed.
* calls :func:`add` after every real call with what it cost.

The check and the add take the same transaction-level advisory lock, so a
check never reads a half-written total. Calls already in flight when the
limit is crossed still land; the 5 dollar margin under the 50 dollar cap
(B31) covers them. The fake provider and self-hosted TEI never touch it.

Print the ledger with ``make budget`` (``python -m scripts.budget report``).
"""

from __future__ import annotations

import asyncio
import os
import sys
from decimal import Decimal

import psycopg

from app.core.config import Settings, get_settings
from app.llm.errors import LlmError

LOCK_KEY = 0x454C4950  # "ELIP": one advisory lock for the ledger
FREE_PROVIDERS = frozenset({"fake", "tei"})

_SCHEMA = """
CREATE TABLE IF NOT EXISTS spend (
    id bigserial PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    session text NOT NULL,
    database text,
    purpose text NOT NULL,
    model text NOT NULL,
    cost_usd numeric(12, 6) NOT NULL CHECK (cost_usd >= 0),
    note text
)
"""

_ready: set[str] = set()


class BudgetExceededError(LlmError):
    """The project's OpenAI budget is spent, or the ledger cannot be checked."""


def ledger_database(settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    return (
        f"{settings.llm_budget_database}_test" if settings.is_test else settings.llm_budget_database
    )


def session_name() -> str:
    return os.environ.get("SESSION_STEP") or get_settings().database_name


async def _connect(settings: Settings) -> psycopg.AsyncConnection:
    name = ledger_database(settings)
    if name not in _ready:
        from app.core.db_admin import ensure_database

        await asyncio.to_thread(ensure_database, name, settings)
    conn = await psycopg.AsyncConnection.connect(
        settings._dsn("postgresql", name), connect_timeout=5
    )
    if name not in _ready:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_KEY,))
            await conn.execute(_SCHEMA)
        _ready.add(name)
    return conn


async def total() -> Decimal:
    settings = get_settings()
    async with await _connect(settings) as conn:
        row = await (await conn.execute("SELECT coalesce(sum(cost_usd), 0) FROM spend")).fetchone()
    return Decimal(row[0]) if row else Decimal(0)


async def check(provider: str, purpose: str) -> None:
    """Refuse the call when the budget is spent or the ledger is unreachable."""
    if provider in FREE_PROVIDERS:
        return
    settings = get_settings()
    limit = Decimal(str(settings.llm_hard_budget_usd))
    try:
        async with await _connect(settings) as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_KEY,))
            row = await (
                await conn.execute("SELECT coalesce(sum(cost_usd), 0) FROM spend")
            ).fetchone()
            spent = Decimal(row[0]) if row else Decimal(0)
    except Exception as exc:
        raise BudgetExceededError(
            f"Refusing the {purpose!r} call: the spend ledger could not be read "
            f"({type(exc).__name__}: {exc}). The budget guard fails closed."
        ) from exc
    if spent >= limit:
        raise BudgetExceededError(
            f"Refusing the {purpose!r} call: OpenAI spend is ${spent:.4f}, at or above the "
            f"hard budget of ${limit:.2f} (LLM_HARD_BUDGET_USD)."
        )


async def add(
    provider: str, purpose: str, model: str, cost: Decimal | None, note: str | None = None
) -> None:
    """Add one real call's cost. A failed write is raised: it must not pass silently."""
    if provider in FREE_PROVIDERS or cost is None:
        return
    settings = get_settings()
    async with await _connect(settings) as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_KEY,))
        await conn.execute(
            "INSERT INTO spend (session, database, purpose, model, cost_usd, note) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (session_name(), settings.database_name, purpose, model, cost, note),
        )


async def summary() -> dict[str, object]:
    """The ledger by session and purpose, with the total and the hard limit (read-only,
    for the admin console, P3-S8)."""
    settings = get_settings()
    async with await _connect(settings) as conn:
        rows = await (
            await conn.execute(
                "SELECT session, purpose, count(*), sum(cost_usd), max(created_at) FROM spend "
                "GROUP BY 1, 2 ORDER BY 1, 4 DESC"
            )
        ).fetchall()
    limit = Decimal(str(settings.llm_hard_budget_usd))
    grand = sum((Decimal(r[3]) for r in rows), Decimal(0))
    return {
        "rows": [
            {
                "session": r[0],
                "purpose": r[1],
                "calls": int(r[2]),
                "cost_usd": float(r[3]),
                "last_at": r[4],
            }
            for r in rows
        ],
        "total_usd": float(grand),
        "limit_usd": float(limit),
        "left_usd": float(max(limit - grand, Decimal(0))),
    }


async def report() -> str:
    settings = get_settings()
    async with await _connect(settings) as conn:
        rows = await (
            await conn.execute(
                "SELECT session, purpose, count(*), sum(cost_usd) FROM spend "
                "GROUP BY 1, 2 ORDER BY 1, 4 DESC"
            )
        ).fetchall()
    lines = [f"{'session':<24} {'purpose':<28} {'calls':>7} {'cost_usd':>12}"]
    grand = Decimal(0)
    for session, purpose, calls, cost in rows:
        grand += Decimal(cost)
        lines.append(f"{session:<24} {purpose:<28} {calls:>7} {Decimal(cost):>12.6f}")
    limit = Decimal(str(settings.llm_hard_budget_usd))
    lines.append(f"{'TOTAL':<24} {'':<28} {'':>7} {grand:>12.6f}")
    lines.append(f"hard budget ${limit:.2f}; left ${max(limit - grand, Decimal(0)):.6f}")
    return "\n".join(lines)


async def _main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[1] == "report":
        sys.stdout.write(await report() + "\n")
        return 0
    if len(argv) >= 6 and argv[1] == "add":  # add <session> <purpose> <cost> <note>
        settings = get_settings()
        async with await _connect(settings) as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_KEY,))
            await conn.execute(
                "INSERT INTO spend (session, database, purpose, model, cost_usd, note) "
                "VALUES (%s, NULL, %s, 'manual', %s, %s)",
                (argv[2], argv[3], Decimal(argv[4]), argv[5]),
            )
        return 0
    sys.stdout.write(
        "usage: python -m app.llm.budget report | add <session> <purpose> <cost> <note>\n"
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main(sys.argv)))
