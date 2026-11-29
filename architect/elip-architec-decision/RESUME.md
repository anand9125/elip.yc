# Resume point: 2026-11-29, paused for shutdown

Anand stopped work for the night and turned the laptop off. Everything was
paused cleanly. This file is the exact state, and what to do first when
work starts again. The orchestrator reads this file first on resume, then
`STATUS.md` and `02-decisions.md`.

## How to start again (for Anand)

1. Open a terminal and resume the orchestrator session:

   ```
   cd /home/anand/Dev && claude --continue
   ```

   (If that opens a different conversation, use `claude --resume` and pick
   the one about elip-yc.)

2. Say: **"continue from RESUME.md"**. The orchestrator does the rest.

Nothing else is needed. Do not start the worker sessions by hand.

## State at the pause

### On `main` (pushed to `github.com/anand9125/elip.yc`)

| Phase | State |
|---|---|
| Phase 1: Core engine | Complete |
| Phase 2: Candidate side | Complete |
| Phase 3: Company side | 7 of 8 steps merged; the last (P3-S8) is built and proven, not yet merged |
| Phase 4-local: Complete and polished | L5 merged; L1, L2, L3 built or nearly built, not merged; L4 and L6 not started |
| Phase 6: Production | Deferred until Anand says go (A21) |

Last full check on `main` (with L5): 901 backend, 70 web, 12 browser tests
at the P3-S7 merge; L5 and P3-S4 merged as trees their sessions tested.

### Four paused worker sessions

Each one's unfinished work is saved as a "WIP: paused for shutdown" commit
on its own local branch. The worktrees are intact under
`/home/anand/Dev/elip-yc-worktrees/`. None of these branches is pushed.

| Step | Branch | Worktree | Where it stopped | What is left for it |
|---|---|---|---|---|
| P3-S8 Company side completed + Phase 3 gate | `p3-s8-company-gate` | `p3-s8-company-gate` | Reported "done with gaps" (real walk-through passed). Was partway through `git merge main` (L5); the merge is committed inside the WIP commit, unverified | Check the merge result (the proxy keeps `/jobs/<slug>` public and `/jobs/<slug>/apply` guarded; one product-name setting and test; regenerate the API client and contracts README); two small fixes (fee preview says "the offer is before the introduction"; a gate run pauses periodic jobs); `make check` and `make e2e` green (13 + 11 marketing tests); append "## Addendum: integration with main" to its report |
| L1 Local operations | `l1-local-ops` | `l1-local-ops` | Reported "done". Returned with three fixes; had merged main and applied them; its `make check` was still running | Confirm the three fixes (e2e backend forces the console email sender; `scripts/compose.sh` ignores a dead `DOCKER_HOST` and `make doctor` explains it; emails say Kith); `make check` and `make e2e` green (23 tests expected before P3-S8 lands); append the addendum |
| L2 Quality pass | `l2-quality` | `l2-quality` | Fixes and real measurements done (3.19 of its 3.50 US dollars spent); its final `make check` was running; **no report written yet** | `git merge main`; `make check` green; write `reports/L2.md` with the before and after numbers it already measured. It should make **no further paid calls** unless a cached run needs none |
| L3 Security and privacy review | `l3-security` | `l3-security` | All eleven areas written; the full backend suite with the new security tests was running; **no report written yet** | Finish the run and fix failures; write `docs/SECURITY.md`; `git merge main`; `make check` green; write `reports/L3.md` |

### Infrastructure

- All tmux sessions are closed. The dev app is stopped.
- The Postgres and mail inbox containers were stopped cleanly. Their data
  is in Docker volumes and survives the shutdown.
- Databases: `elip_real` and `elip_dev` hold the real index (38,538+ jobs,
  embedded); `elip_budget` is the spend ledger; each paused session has
  its own database (`elip_p3_s8`, `elip_l1`, `elip_l2`, `elip_l3`).
- OpenAI spend: **28.99 US dollars**; the guard stops at 45; the ceiling
  is 50 (A18).

## What the orchestrator does first on resume

1. Start the infrastructure. On this machine the shell exports a
   `DOCKER_HOST` that points at a socket that does not exist, so until the
   L1 fix is merged use:

   ```
   cd /home/anand/Dev/elip-yc && env -u DOCKER_HOST make infra
   ```

   Then confirm with `env -u DOCKER_HOST DOCKER_CONTEXT=rootless docker ps`
   and `make budget`.

2. Resume the four sessions, each with its message, using
   `architect/tools/resume-session.sh <step> <slug> "<message>"`. It
   continues the session's own conversation in its worktree. The message
   for each is: "You were paused for a laptop shutdown. Your work was
   saved in a commit named 'WIP: paused for shutdown'. Read
   architect/elip-architec-decision/RESUME.md on main for where you
   stopped and what is left for your step, then finish it. Start any
   check you were waiting on again from the beginning. Do not ask the
   human anything."

   | Command arguments |
   |---|
   | `P3-S8 company-gate` |
   | `L1 local-ops` |
   | `L2 quality` |
   | `L3 security` |

   Start a watcher for each with
   `architect/tools/wait-report-update.sh` (P3-S8 and L1, which already
   have reports) or `architect/tools/wait-report.sh` (L2 and L3).

3. Merge order, one at a time, running `make check` **and** `make e2e` on
   `main` at every merge (read the exit code, not only the "passed" line):
   L1, then P3-S8 (this closes Phase 3), then L2, then L3. Send a session
   back to merge `main` whenever it has moved under it. Push `main` after
   each merge (A20).

4. Then launch L4 (the UI and UX pass over every screen, both sides) and,
   after it, L6 (the final local gate and Anand's test checklist). Their
   briefs are not written yet. Notes for the L4 brief, collected so far:
   - company-side emails adopt the shared email layout;
   - the home page uses the full width on desktop;
   - long shortlist and match pages;
   - the phone tab bar on the company side is tight (six items);
   - no email to the company when an admin decides a refund or claim;
   - the fee form's wording when the offer is before the introduction;
   - revoking a pending invitation has no screen or API;
   - admins cannot download claim evidence from the console;
   - the agent's "I will tell you when the search is done" (if L2 did not
     finish it);
   - thin shortlists and a debatable shortlist pick (a "no payments or
     lending" person shown a claims-and-payouts role at a health insurer);
   - anything in the reports' "rough" lists: `P2-S9`, `P3-S8`, `L1`, `L5`.

5. When L6 passes, tell Anand plainly that the local build is complete
   and give him the checklist. Do not start production work (A21).

## Rules that still hold

- Every decision is the orchestrator's (A19). The OpenAI ceiling is fixed
  (A18). The product is completed locally before production (A21). `main`
  is pushed to GitHub after every merge (A20).
- Worker sessions run on Opus; the orchestrator on Fable (A16).
- At most four or five worker sessions at once on this laptop; close
  Chrome and stop the dev app when the machine is hot.
- When stopping processes, match narrowly: a broad `pkill` on the worker
  pattern killed another session's worker once.
