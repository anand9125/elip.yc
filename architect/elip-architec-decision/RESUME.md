# Resume point: 2026-11-29, local build merged

Everything is on `main`: Phases 1 to 3 and the local steps L1 to L6. No
session is running.

## For Anand

- What it is and how to run it: `README.md`.
- How to run it locally, the mail inbox, the demo world: `docs/LOCAL.md`.
- Your step-by-step test checklist: `docs/TESTING.md`.
- The security record: `docs/SECURITY.md`.

To continue with the orchestrator: `cd /home/anand/Dev && claude --continue`.

## State

- **Not verified:** a full `make check` and `make e2e` on the final commit.
  Anand decided to skip that rerun. Last completed full runs: `make check`
  at L6 commit `55cdfa4` (1,261 backend and 92 web tests, exit 0);
  `make e2e` at the L4 merge (33 tests, exit 0). The orchestrator ran
  `make lint` on the final merged tree (exit 0).
- OpenAI spend: 32.06 US dollars; the guard stops at 45; the ceiling is 50
  (A18).
- In development the morning-digest tick and the paid job refresh are both
  off unless switched on, so `make dev` spends nothing by itself.
- Production has not started and waits for Anand's word (A21).
- No Claude attribution in commits (A22).

## Known limits

See "Is the local build complete?" in `reports/L6.md`, and the known
limits list at the end of `docs/TESTING.md`.

## If work continues

1. `make infra`, then `make budget`.
2. Running `make check` and `make e2e` on `main` (fake provider, no cost)
   would close the one unverified item.
3. Anything Anand finds while testing: write a brief, launch a session
   with `architect/tools/launch-session.sh`, review, merge, push.
