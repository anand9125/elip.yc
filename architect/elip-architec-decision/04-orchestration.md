# Orchestration: how the work is run

## Roles

- **Anand** signs off the decisions in section A of `02-decisions.md`. After
  that he is not asked anything.
- **The orchestrator** (one long-lived session) owns this folder, writes the
  briefs, launches the sessions, reviews and merges their work, keeps
  `STATUS.md` and the decision log current, and makes every decision that is
  not Anand's. It does not write product code.
- **A worker session** builds exactly one step from its brief and writes one
  report.

## The life of a step

1. **Brief.** The orchestrator writes `briefs/<step>.md`. It is
   self-contained: a session that has read nothing else can start from it.
2. **Launch.** The orchestrator creates a branch and a git worktree for the
   step and starts a new Claude Code session there, with the instruction to
   read its brief and execute it.
   - Branch: `p1-s2-jobs`
   - Worktree: `/home/anand/Dev/elip-yc-worktrees/p1-s2-jobs`
   - tmux session: `elip-p1-s2` (attach with `tmux attach -t elip-p1-s2`)
   - Script: `architect/tools/launch-session.sh <step> <slug> <slot>`;
     the slot number gives the session its own ports and database.
3. **Build.** The session works only inside the paths its brief lists. It
   commits to its branch as it goes.
4. **Report.** When its acceptance checks pass, the session writes
   `architect/elip-architec-decision/reports/<step>.md` on its branch,
   and commits it. The orchestrator's watcher
   (`architect/tools/wait-report.sh`) sees the commit.
5. **Review.** The orchestrator reads the report, runs the checks itself in
   the worktree, and reads the diff.
6. **Merge or return.** If the checks pass, the orchestrator merges the
   branch into `main`, updates `STATUS.md`, and copies lasting choices into
   `02-decisions.md`. If not, it sends the session a list of what to fix.
7. **Close.** The worktree is removed after the merge.

## What a brief contains

```
# <step id>: <name>
Goal            one paragraph: what exists when this is done
Read first      the files to read before starting
You own         the paths this session may create and change
Do not touch    everything else, named where it matters
Contracts       the interfaces to implement or call, exactly
Build           the work, in order
Acceptance      commands that must pass, and what they must show
Out of scope    what the next steps will do, so it is not done here
Report          the report template
```

## What a report contains

```
# Report: <step id>
Status          done | done with gaps | blocked
What was built  a short list, with paths
How to verify   the exact commands, and the output to expect
Results         test counts, eval numbers, timings, what was measured
Choices made    each local decision and why
Deviations      anything that differs from the brief, and why
Change requests changes needed outside the owned paths
Not done        anything skipped, with the reason
Follow-ups      what a later step should know
```

A report states what was run and what was seen. "Should work" is not a
result.

## Rules for worker sessions

1. Read the brief and the files it lists before writing anything.
2. Stay inside the owned paths. If something outside them must change, write
   a change request in the report; do not make the change.
3. Do not ask the human. When the brief is unclear, choose what best fits
   `02-decisions.md`, record it under "Choices made", and continue.
4. The schema belongs to the orchestrator. A session that needs a new column
   writes the migration on its branch and lists it under "Change requests".
   The orchestrator orders the migrations when it merges.
5. Call other modules only through their `service.py` and `contracts/`. If
   that module is not built yet, code against the contract and use the
   fixtures.
6. All LLM calls go through `app/llm`.
7. Ship tests with the code. `make lint` and `make test` must pass before the
   report is written.
8. Never commit secrets. Keys come from the environment.
9. Do not merge, rebase onto `main`, or push. The orchestrator does that.

## How parallel work stays safe

- **Ownership.** Each step owns a module folder, its tests and its fixtures.
  Two sessions in the same wave never own the same path.
- **Fixed contracts.** The foundation step creates the schema and the
  contract types for all modules before any parallel work starts.
- **Fixtures.** Sample jobs, resumes and profiles exist from the foundation
  step, so the match engine can be built before real ingestion is finished.
- **One merger.** Only the orchestrator writes to `main`. Merges happen one
  at a time, with the checks run after each.

## What the orchestrator keeps current

- `STATUS.md`: updated on every launch, report, return and merge.
- `02-decisions.md`: every lasting decision, on the day it is made.
- `phases/phase-N.md`: marked up when the plan for a phase changes.
- A commit on `main` for every one of these changes.
