# Rules for the local polish sessions (L1, L2, L5) running beside P3-S8

Anand decided (A21) that the whole product is finished and polished on the
local machine before any production work. These sessions do that. They
run at the same time as P3-S8, which is completing the company side and
may touch `web/` app screens and any backend module for small fixes.

## Read first, every session

1. `CLAUDE.md`
2. `architect/elip-architec-decision/00-context.md`
3. `architect/elip-architec-decision/02-decisions.md` (all; A18, A19, A21
   and B44 to B49 are the recent ones)
4. `architect/elip-architec-decision/03-phases.md`, the last section
   ("Re-cut of the remaining work")
5. The reports your brief names.

## Staying out of each other's way

- Change only the paths your brief gives you. If you must touch one line
  elsewhere (a router mount, an export), keep it to that line and list it
  in your report.
- Before you write your report, run `git merge main` (you are permitted),
  resolve conflicts keeping both sides, re-chain your migration if you
  have one so `alembic heads` shows one head, regenerate the contracts
  README, and get `make check` green on the merged tree.
- Never run `scripts/e2e-backend.sh` by hand against your session
  database. Use `make e2e`, which uses its own `_e2e` database.
- Your `DB_NAME` (in `.env.session`) is a copy of the real index with real
  people and matches. Do not seed or drop it.

## Money (A18)

Total OpenAI spend may never pass 50 US dollars; the guard stops at 45
and about 25.5 is spent. Build and test on the fake provider. Real calls
only where your brief lists them, inside your limit, with `--cache` on
evals. Check `make budget` before and after.

## The product name (B48)

The working public name is **Kith**. It lives in one config value on each
side (`PRODUCT_NAME` and `NEXT_PUBLIC_PRODUCT_NAME`); nothing else may
hard-code it. The codename `elip-yc` stays in code, package names and the
repository. Never use Elip's name, logo, wording or page designs.
