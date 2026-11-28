# elip-yc

An AI recruiter that works both sides of hiring. The plan, architecture and
decisions live in `architect/elip-architec-decision/`. Start at its
`README.md`.

## If you are a worker session

You were started to build one step. Your brief is
`architect/elip-architec-decision/briefs/<your step>.md`.

1. Read your brief and the files it lists before writing anything.
2. Change only the paths your brief says you own.
3. Do not ask the human. When something is unclear, choose what best fits
   `architect/elip-architec-decision/02-decisions.md`, record the choice in
   your report, and continue.
4. Call other modules only through their `service.py` and
   `backend/app/contracts`. All LLM calls go through `backend/app/llm`.
5. Ship tests. `make lint` and `make test` must pass before you report.
6. Never commit secrets.
7. Commit to your own branch. Do not merge, rebase onto `main`, or push.
8. When done, write
   `architect/elip-architec-decision/reports/<your step>.md` using the
   template in `04-orchestration.md`, commit it, and notify the orchestrator.

## If you are the orchestrator

You own `architect/`, `main`, and every decision that is not Anand's. You do
not write product code. Follow `04-orchestration.md`.
