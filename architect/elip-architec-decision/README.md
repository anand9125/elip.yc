# Architecture and plan: start here

This folder is the single source of truth for the project. The orchestrator
session owns it. Worker sessions read it and never edit it, except to add
their own report under `reports/`.

## Read in this order

| File | What it holds |
|---|---|
| `00-context.md` | What we are building, for whom, and what "done" means |
| `01-architecture.md` | First principles, the six systems, stack, repo layout, data model |
| `02-decisions.md` | Every decision, who made it, and why. The log grows; nothing is deleted |
| `03-phases.md` | All five phases, their order, and what runs in parallel |
| `04-orchestration.md` | How sessions get work, report back, and get merged |
| `phases/phase-N.md` | The detailed steps of one phase |
| `STATUS.md` | The live board: which step is where right now |
| `briefs/` | One self-contained brief per step. A session starts from its brief |
| `reports/` | One report per finished step, written by the session that did it |

## The rules in one paragraph

Work is cut into steps. Each step has one brief, one branch, one session and
one report. A session touches only the paths its brief gives it. The
orchestrator reviews the report, runs the checks, merges the branch, and
updates `STATUS.md` and `02-decisions.md`. Sessions do not ask the human
anything: when something is unclear they choose the option that best fits
`02-decisions.md`, write the choice in their report, and keep going.
