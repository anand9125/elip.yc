# Status board

Updated by the orchestrator on every launch, report, return and merge.

States: `planned` → `briefed` → `running` → `reported` → `merged`
(or `returned` when sent back for fixes, `blocked` when stuck).

**Now:** Phase 1, wave 2. The Foundation is merged. Five sessions are
running in parallel on Opus: Jobs, People, Evals, Auth and web shell,
Match engine.

## Phase 1: Core engine

| Step | Name | State | Branch | Report | Merged |
|---|---|---|---|---|---|
| P1-S1 | Foundation | merged | `p1-s1-foundation` | `reports/P1-S1.md` | 2026-11-28, `493efd0` |
| P1-S2 | Jobs | running | `p1-s2-jobs` | | |
| P1-S3 | People | running | `p1-s3-people` | | |
| P1-S4 | Evals and LLM operations | running | `p1-s4-evals` | | |
| P1-S5 | Auth and web shell | running | `p1-s5-auth-web` | | |
| P1-S6 | Match engine v1 | running | `p1-s6-matching` | | |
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
| 2026-11-28 | P1-S1 reported "done with gaps". Orchestrator review: `make check` passes (192 backend, 6 web tests); real OpenAI structured calls succeed on both tiers and on `JudgeVerdict`; TEI proven on CPU under a 5 GB cap. Merged as `493efd0` |
| 2026-11-28 | Gaps carried forward from P1-S1: job fixtures are rule-filled (P1-S4 labels its own golden set); full-index embedding needs the GPU (P1-S2 prepares the backfill) |
| 2026-11-28 | Wave 2 briefs written (`P1-wave2-rules.md`, `P1-S2` to `P1-S6`) and five sessions launched on Opus |
