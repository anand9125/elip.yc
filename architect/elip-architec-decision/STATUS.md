# Status board

Updated by the orchestrator on every launch, report, return and merge.

States: `planned` → `briefed` → `running` → `reported` → `merged`
(or `returned` when sent back for fixes, `blocked` when stuck).

**Now:** Phase 1, wave 2. Merged: Foundation, Auth and web shell, Evals,
People, Match engine. Jobs is the last one still running. Then P1-S7
Integration and P1-S8 Match quality.

## Phase 1: Core engine

| Step | Name | State | Branch | Report | Merged |
|---|---|---|---|---|---|
| P1-S1 | Foundation | merged | `p1-s1-foundation` | `reports/P1-S1.md` | 2026-11-28, `493efd0` |
| P1-S2 | Jobs | running | `p1-s2-jobs` | | |
| P1-S3 | People | merged | `p1-s3-people` | `reports/P1-S3.md` | 2026-11-28, `bd75905` |
| P1-S4 | Evals and LLM operations | merged | `p1-s4-evals` | `reports/P1-S4.md` | 2026-11-28, `588f2ba` |
| P1-S5 | Auth and web shell | merged | `p1-s5-auth-web` | `reports/P1-S5.md` | 2026-11-28, `bac83cc` |
| P1-S6 | Match engine v1 | merged | `p1-s6-matching` | `reports/P1-S6.md` | 2026-11-28 |
| P1-S7 | Integration | planned | | | |
| P1-S8 | Match quality (added, B26) | planned | | | |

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
| 2026-11-28 | P1-S5 reported "done". Orchestrator review: `make check` passes (251 backend, 16 web), Playwright sign-in suite passes (3), screenshots checked. Merged as `bac83cc` |
| 2026-11-28 | P1-S4 reported "done with gaps". Merged as `588f2ba` after ordering its migration behind P1-S5's; `make check` on the merged tree passes (291 backend, 16 web). Spend: 0.64 US dollars |
| 2026-11-28 | Carried forward from P1-S4: the `match` golden set has only 2 `fit` and 0 `strong_fit` pairs, because fixture jobs are mostly outside the fixture people's countries. A v2 set is needed once real jobs are ingested (P1-S7). Baseline judge to beat: label accuracy 0.87, status accuracy 0.90, 1 hard failure |
| 2026-11-28 | P1-S3 reported "done" (12 of 12 fixture resumes parsed, nothing invented, 0.24 US dollars). Trial merge failed one test: the parser's 200-letter guard rejects the eval's short trap resumes. Returned to the session with a fix list |
| 2026-11-28 | P1-S6 reported "done with gaps" (2.32 US dollars). Trial merge is clean; the one failing test is the eval test that assumes a stub, fixed as part of the P1-S3 return. Real judge on golden set v1: hard failures 0, dealbreaker recall 1.0, reasons grounded 1.0, but status accuracy 0.62 and label accuracy 0.60: it ruled out all 22 "stretch" pairs. See B25 and B26 |
| 2026-11-28 | P1-S3 fix came back: parser threshold lowered to 20 letters, eval test forces the stub. Real `resume_parsing` eval passes every threshold (profile accuracy 0.98, 0 ungrounded values). Merged as `bd75905` |
| 2026-11-28 | P1-S6 merged on top after resolving one test conflict (`BUILT` now lists people and matching). `make check` on the merged tree: 444 backend, 16 web tests pass |
| 2026-11-28 | Open items for P1-S7 and P1-S8: five wrong `work_authorization` labels in the resume golden set; the `grounding-no-dates` label disagrees with the "current job" rule; `search_profiles` needs a company domain for public jobs; the gateway should return cost to the caller; `jobs.service.search` must order deterministically |
