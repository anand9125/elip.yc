# Resume point: 2026-11-29 (evening), paused at Anand's request

Anand asked to stop everything. All sessions are closed, the app is
stopped and the containers are shut down cleanly. This file is the exact
state and what to do first when work starts again. The orchestrator reads
this file first on resume, then `STATUS.md` and `02-decisions.md`.

## How to start again (for Anand)

1. Open a terminal and resume the orchestrator session:

   ```
   cd /home/anand/Dev && claude --continue
   ```

   (If that opens a different conversation, use `claude --resume` and pick
   the one about elip-yc.)

2. Say: **"continue from RESUME.md"**.

## State at the pause

### On `main` (pushed to `github.com/anand9125/elip.yc`)

| Phase | State |
|---|---|
| Phase 1: Core engine | Complete |
| Phase 2: Candidate side | Complete |
| Phase 3: Company side | Complete |
| L1 Local operations | Merged |
| L2 Quality pass | Merged |
| L3 Security and privacy review | Merged |
| L4 UI and UX pass | Merged |
| L5 Launch surface | Merged |
| **L6 Final local gate** | **Nearly done, not merged** (see below) |
| Phase 6: Production | Deferred until Anand says go (A21) |

Last results on `main` (at the L4 merge): 1,252 backend tests passed plus
the one access-rule guard fixed at merge; security suite 228 passed; web
checks clean; 33 browser tests passed; both exit codes 0.

### The one paused session: L6

- Branch `l6-final-gate`, worktree
  `/home/anand/Dev/elip-yc-worktrees/l6-final-gate`, local only. Its work
  is saved in a commit named "WIP: paused for shutdown".
- **Done on the branch:** both real walk-throughs (candidate and company)
  passed in a real browser; 108 screenshots under
  `web/test-results/final-gate/`; `README.md` (81 lines);
  `docs/TESTING.md`, Anand's checklist (269 lines); a draft report
  `reports/L6.md` (327 lines); the eval suites run; five bugs found on the
  walks and fixed with tests:
  1. a spoken "never on site" dealbreaker was silently dropped;
  2. `WORKER_PERIODIC=false` did not actually pause the periodic jobs;
  3. the digest went to the email printed on the resume, not the sign-in
     address;
  4. the digest said "Check: Check:";
  5. `DB_NAME` in `.env` was ignored by the make targets.
- **Not finished:** its last `make check` and `make e2e` were still running
  when it was paused (e2e about two-thirds through), so the report's final
  numbers are not filled in and nothing is verified on the final commit.
- **It has spent 2.37 US dollars against a 2.00 limit and must make no
  further paid calls.**

### Important: scheduled jobs on `main` spend money

On `main`, `WORKER_PERIODIC=false` does **not** pause the periodic jobs
(bug 2 above; the fix is on the L6 branch only). Starting `make dev` on
`main` with a real key runs the morning digest for sample people, each a
paid match search. This cost 0.70 US dollars on 2026-11-29 when the
orchestrator started the app for Anand. Until L6 is merged, do not run
`make dev` on `main` with `LLM_PROVIDER=openai` unless the digest is
switched off another way (for example `LLM_PROVIDER=fake`), and cancel any
`delivery.send_digest` tasks left in the queue.

### Infrastructure

- All tmux sessions are closed. The dev app is stopped.
- The Postgres and mail inbox containers were stopped cleanly; their data
  is in Docker volumes.
- Databases: `elip_real` and `elip_dev` hold the real index (39,197 jobs,
  embedded). `elip_dev` also holds the demo world (`make demo`; remove it
  with `make demo-reset`). `elip_budget` is the spend ledger. `elip_l6` is
  the paused session's database. `elip_dev_old_*` is a leftover copy that
  must be renamed away, never dropped (B51).
- OpenAI spend: **32.06 US dollars**; the guard stops at 45; the ceiling
  is 50 (A18).

## What the orchestrator does first on resume

1. Start the infrastructure: `cd /home/anand/Dev/elip-yc && make infra`
   (it now works despite the dead `DOCKER_HOST` in this machine's shell),
   then `make budget`.

2. Resume L6 with
   `architect/tools/resume-session.sh L6 final-gate "<message>"` and this
   message: "You were paused for a shutdown. Your work is saved in a
   commit named 'WIP: paused for shutdown'. Read
   architect/elip-architec-decision/RESUME.md on main (git show
   main:architect/elip-architec-decision/RESUME.md) and finish your step
   on the fake provider only: you have spent 2.37 of your 2.00 limit and
   must make no paid OpenAI call of any kind. Add one more fix: in
   development the morning-digest tick must be off by default, exactly as
   the paid job refresh already is, with a setting to turn it on, a test,
   and a line in docs/LOCAL.md and docs/TESTING.md; starting make dev with
   a real key must not spend money unless the person clicks something.
   Then run make check and make e2e from the beginning, read both exit
   codes, fill the final numbers into your report, commit and stop. Do not
   ask the human anything."
   Start a watcher with `architect/tools/wait-report-update.sh L6 final-gate`.

3. When it reports: review, merge `l6-final-gate` into `main` (main has
   only architect changes since it branched, so the merged tree should
   equal the tested one), run `make check` and `make e2e` on `main` and
   read both exit codes, commit and push.

4. Tell Anand plainly that the local build is complete, list what is not,
   and point him to `docs/TESTING.md` and `README.md`. Do not start
   production work (A21).

5. If Anand wants to test before L6 is merged, start the app with the
   digest unable to spend (see "Important" above).

## Rules that still hold

- Every decision is the orchestrator's (A19). The OpenAI ceiling is fixed
  (A18). The product is completed locally before production (A21). `main`
  is pushed to GitHub after every merge (A20).
- Worker sessions run on Opus; the orchestrator on Fable (A16).
- Every merge runs `make check` and `make e2e` on `main`, reading the exit
  codes, not only the "passed" line.
- When stopping processes, match narrowly; never drop `elip_dev` (B51).
