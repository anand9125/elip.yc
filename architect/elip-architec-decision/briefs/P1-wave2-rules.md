# Rules for the five parallel sessions of Phase 1 (P1-S2 to P1-S6)

Five sessions are building at the same time, each on its own branch and in
its own worktree, all started from the same merged Foundation. Read this
before your own brief. Where your brief and this file disagree, your brief
wins.

## Read first, every session

1. `CLAUDE.md`
2. `architect/elip-architec-decision/01-architecture.md`
3. `architect/elip-architec-decision/02-decisions.md`
4. `architect/elip-architec-decision/reports/P1-S1.md` (what the Foundation
   built, its choices, and its "Follow-ups" list, which is addressed to you)
5. `backend/app/contracts/README.md` (every contract and service signature)
6. Your section of `architect/elip-architec-decision/phases/phase-1.md`

## Your environment

- `.env.session` in your worktree gives you your own `DB_NAME`, `API_PORT`
  and `WEB_PORT`. Start with `make infra && make db && make seed`.
- `.env` is a link to the shared secrets and holds a working
  `OPENAI_API_KEY`. Never print, copy or commit it.
- Postgres is shared (port 5544); your database is yours alone.
- `make check` must pass before you report. It runs on the fake provider.

## Shared files: how to avoid collisions

| File | Rule |
|---|---|
| Your module folder and its tests | Yours. Change freely |
| Another module's folder | Never. Call its `service.py`; if it is still a stub, code against the contract and test with the fixtures or a fake |
| `backend/app/contracts/` | Additive changes only (a new optional field, a new type), and only when you cannot do without. Regenerate the README with `uv run python -m scripts.contracts_doc` and list the change under "Change requests" |
| `backend/app/llm/` | Only P1-S4 edits it. Everyone else calls it |
| `backend/pyproject.toml`, `uv.lock` | You may add a dependency. List it in your report; the orchestrator re-locks on merge |
| Migrations | If you need a schema change, add ONE migration file whose revision id starts with your step (`p1s2_...`), with `down_revision = "0001"`. Update `EXPECTED_TABLES` if you add a table. The orchestrator puts the migrations in order on merge |
| `web/` | Only P1-S5 edits it |
| `Makefile`, `docker-compose.yml`, root `scripts/` | Only if your brief says so |
| `architect/` | Only your own report |

## Prompts

Until the prompt registry from P1-S4 is merged, keep each prompt as a file
in your module: `backend/app/<module>/prompts/<name>.v<N>.md`, load it with
a small helper in your module, and pass `prompt_version="<name>.v<N>"` to
the gateway. A changed prompt is a new file with a higher `N`.

## Models and spending

- Use the gateway's `fast` tier for extraction and bulk work, and the
  `smart` tier for judgment. Do not hard-code model names.
- Each brief has a spending limit for real OpenAI calls. Stay under it.
  Report what you spent, summed from the `llm_calls` table.
- Develop against the fake provider; use real calls to measure and to prove
  acceptance.

## Embeddings

- Tests use the fake embedder.
- A real embedding server (TEI on CPU, port 8544) can run on this machine.
  It needs 2.5 GB of memory and is slow: about 1 second for a short text and
  about 8 seconds for a 600-token text. It is good for queries, profiles and
  a few hundred jobs. The full job index waits for a GPU endpoint.
- Real and fake vectors must never be compared: filter on
  `embedding_model` (decision B12).

## Eval targets (fixed names; P1-S4 builds suites against them)

| Suite | Target | Built by |
|---|---|---|
| `job_enrichment` | `app.jobs.enrich:enrich_posting` | P1-S2 |
| `resume_parsing` | `app.people.parsing:parse_resume_text` | P1-S3 |
| `match` | `app.matching.judge:judge_pair` | P1-S6 |

If you build one of these targets, use exactly that module path and
function name, make it `async`, and document its arguments and return type
in your report. The suites are joined to the real targets in P1-S7; in this
wave you measure your own target on the fixtures and report the numbers.

## Machine limits

This machine has about 8 GB of free memory shared by all five sessions. Do
not start heavy processes you do not need, stop servers when you are done
with them, and do not run load tests.
