# Status board

Updated by the orchestrator on every launch, report, return and merge.

States: `planned` → `briefed` → `running` → `reported` → `merged`
(or `returned` when sent back for fixes, `blocked` when stuck).

**Now:** Phase 1 has started. P1-S1 Foundation is running, alone. The five
parallel steps launch when it is merged.

## Phase 1: Core engine

| Step | Name | State | Branch | Report | Merged |
|---|---|---|---|---|---|
| P1-S1 | Foundation | running | `p1-s1-foundation` | | |
| P1-S2 | Jobs | planned | | | |
| P1-S3 | People | planned | | | |
| P1-S4 | Evals and LLM operations | planned | | | |
| P1-S5 | Auth and web shell | planned | | | |
| P1-S6 | Match engine v1 | planned | | | |
| P1-S7 | Integration | planned | | | |

## Phases 2 to 5

Planned in `03-phases.md`. Briefs are written when the phase before reaches
its gate.

## Log

| Date | Event |
|---|---|
| 2026-11-28 | Plan written: context, architecture, decisions, phases, orchestration, Phase 1 detail |
| 2026-11-28 | Anand decided: OpenAI for chat, self-hosted embeddings as in Libra, design for scale |
| 2026-11-28 | All section A decisions signed off. Launch scripts written. P1-S1 brief written and session launched |
