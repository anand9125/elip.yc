# Rules for the early Phase 2 sessions (P2-S1, P2-S3, P2-S4, P2-S6)

Four backend sessions start now, while P1-S7 Integration is still running
and owns `web/`, `app/llm`, `app/matching`, `app/jobs`, `app/people`,
`app/companies`, the `Makefile` and `docker-compose.yml`. You build next to
it without touching those. Where your brief and this file disagree, your
brief wins.

## Read first, every session

1. `CLAUDE.md`
2. `architect/elip-architec-decision/00-context.md`
3. `architect/elip-architec-decision/01-architecture.md`
4. `architect/elip-architec-decision/02-decisions.md` (all of it; A17, A18
   and B25 to B33 are recent)
5. `backend/app/contracts/README.md`
6. The reports of the modules you call, in
   `architect/elip-architec-decision/reports/`

## Money: the hard rule (A18)

Total OpenAI spend for the whole project may never pass 50 US dollars. A
shared ledger and a guard in the gateway are being built by P1-S7 right now
and are **not on your branch yet**.

- **Make no real OpenAI call until the guard is on your branch.** The guard
  is the module `backend/app/llm/budget.py`. Until it exists, set
  `LLM_PROVIDER=fake` and `EMBEDDING_PROVIDER=fake` for everything you run.
- Build and test everything on the fake provider first.
- When that is done, run `git merge main` (you are permitted to do this).
  If `backend/app/llm/budget.py` is now present, resolve any conflicts, get
  `make check` green again, and do the real measurements in your brief,
  inside your spending limit.
- If the guard is still not there, write your report with status
  "done, real measurement pending", commit, and stop. The orchestrator will
  wake you when it is merged.
- Never print, copy or commit the key.

## Shared files

| File | Rule |
|---|---|
| The paths your brief gives you | Yours |
| `backend/app/<module>/api.py`, `tasks.py`, `service.py`, `models.py` of a module two sessions share | Put your code in your own subpackage; in the shared file add only the one or two lines that mount your router or import your tasks |
| `backend/app/contracts/` | Additive only, and only if you cannot do without. Regenerate the README and list it under "Change requests" |
| Migrations | At most ONE file, revision id starting with your step (`p2s1_...`), `down_revision = "p1s2_jobs"`. The orchestrator orders them on merge |
| `backend/pyproject.toml`, `uv.lock` | You may add a dependency; list it in your report |
| Everything P1-S7 owns (listed above) | Do not edit. Call services through `service.py` |
| `architect/` | Only your own report |

## Your environment

`.env.session` gives you your own `DB_NAME` and ports. Start with
`make infra && make db && make seed`. Your database has the fixtures only
(300 jobs, 12 people). `make check` must pass before you report.

## Prompts and evals

- Prompts are versioned files loaded through `app.llm.prompts`
  (`backend/app/<module>/prompts/<name>.v<N>.md`).
- Every LLM behaviour you add gets a small golden set under
  `backend/fixtures/golden/<suite>/` with a `GUIDE.md`, and a suite config
  in `backend/app/evals/suites/` with thresholds and their reasons. Look at
  the three existing suites and copy their shape. The suite must run on its
  stub with `make eval suite=<name> args="--stub"`.
- Use the `fast` tier unless judgment needs `smart`. Say which and why.

## Machine limits

Five sessions share this machine. Do not start servers you do not need,
stop what you start, and do not run load tests.
