# Status board

Updated by the orchestrator on every launch, report, return and merge.

States: `planned` → `briefed` → `running` → `reported` → `merged`
(or `returned` when sent back for fixes, `blocked` when stuck).

**Now: the local build is merged (2026-11-29).** Phases 1 to 3 and L1 to L6
are on `main`. Not verified: a full `make check` and `make e2e` on the
final commit (skipped by Anand's decision). Production waits for Anand's
word (A21).

## Phase 1: Core engine

| Step | Name | State | Branch | Report | Merged |
|---|---|---|---|---|---|
| P1-S1 | Foundation | merged | `p1-s1-foundation` | `reports/P1-S1.md` | 2026-11-28, `493efd0` |
| P1-S2 | Jobs | merged | `p1-s2-jobs` | `reports/P1-S2.md` | 2026-11-28, `cd542b7` |
| P1-S3 | People | merged | `p1-s3-people` | `reports/P1-S3.md` | 2026-11-28, `bd75905` |
| P1-S4 | Evals and LLM operations | merged | `p1-s4-evals` | `reports/P1-S4.md` | 2026-11-28, `588f2ba` |
| P1-S5 | Auth and web shell | merged | `p1-s5-auth-web` | `reports/P1-S5.md` | 2026-11-28, `bac83cc` |
| P1-S6 | Match engine v1 | merged | `p1-s6-matching` | `reports/P1-S6.md` | 2026-11-28 |
| P1-S7 | Integration | merged | `p1-s7-integration` | `reports/P1-S7.md` | 2026-11-28, `d0de202` |
| P1-S8 | Match quality (added, B26) | merged | `p1-s8-match-quality` | `reports/P1-S8.md` | 2026-11-28, `da19caf` |

## Phase 2: Candidate product (early start, B33)

| Step | Name | State | Branch | Report | Merged |
|---|---|---|---|---|---|
| P2-S1 | Memory | merged | `p2-s1-memory` | `reports/P2-S1.md` | 2026-11-28 |
| P2-S3 | Resume tailoring | merged | `p2-s3-tailoring` | `reports/P2-S3.md` | 2026-11-28, `7f3c92b` |
| P2-S4 | Digest and notifications | merged | `p2-s4-digest` | `reports/P2-S4.md` | 2026-11-28 |
| P2-S6 | Candidate agent | merged | `p2-s6-agent` | `reports/P2-S6.md` | 2026-11-28 |
| P2-S2 | Matches UI | done inside P1-S7; polish is in P2-S5 | | | |
| P2-S5 | Settings, privacy, notifications UI, matches polish | merged | `p2-s5-settings` | `reports/P2-S5.md` | 2026-11-28 |
| P2-S7 | Chat UI and resume tailoring UI | merged | `p2-s7-chat-ui` | `reports/P2-S7.md` | 2026-11-28 |
| P2-S8 | Backend hardening | merged | `p2-s8-hardening` | `reports/P2-S8.md` | 2026-11-29, `2b1e968` |
| P2-S9 | Phase 2 gate: web picks up backend changes, full candidate flow proven | merged | `p2-s9-gate` | `reports/P2-S9.md` | 2026-11-29, `e8f8781` |
| P2-S10 | Match judge v6 (added) | merged | `p2-s10-judge` | `reports/P2-S10.md` | 2026-11-29 |

## Phase 3: Company product (early start)

| Step | Name | State | Branch | Report | Merged |
|---|---|---|---|---|---|
| P3-S1 | Organizations, members and access | merged | `p3-s1-orgs` | `reports/P3-S1.md` | 2026-11-29, `717a2eb` |
| P3-S2 | Roles and shortlists | merged | `p3-s2-roles` | `reports/P3-S2.md` | 2026-11-29, `0242848` |
| P3-S3 | Introductions | merged | `p3-s3-intros` | `reports/P3-S3.md` | 2026-11-29, `897d5e6` |
| P3-S5 | Hires and fees | merged | `p3-s5-hires` | `reports/P3-S5.md` | 2026-11-29 |
| P3-S4 | Hosted applications and public job pages (backend) | merged | `p3-s4-applications` | `reports/P3-S4.md` | 2026-11-29 |
| P3-S6 | Company agent and company-facing explanations | merged | `p3-s6-company-agent` | `reports/P3-S6.md` | 2026-11-29 |
| P3-S7 | Company screens, first pass | merged | `p3-s7-company-ui` | `reports/P3-S7.md` | 2026-11-29, `fbef33c` |
| P3-S8 | Company side completed, and the Phase 3 gate | merged | `p3-s8-company-gate` | `reports/P3-S8.md` | 2026-11-29, `58c7167` |
| P3-S9 | (folded into P3-S8) | | | | |

## Phase 4-local: Complete and polished (A21, B44)

| Step | Name | State | Branch | Report | Merged |
|---|---|---|---|---|---|
| L1 | Local operations: mail inbox, scheduled jobs, `make demo` | merged | `l1-local-ops` | `reports/L1.md` | 2026-11-29, `8f4eff7` |
| L2 | Quality pass | merged | `l2-quality` | `reports/L2.md` | 2026-11-29, `6be91ad` |
| L3 | Security and privacy review | merged | `l3-security` | `reports/L3.md` | 2026-11-29 |
| L4 | UI and UX pass, both sides | merged | `l4-ui-ux` | `reports/L4.md` | 2026-11-29 |
| L5 | Launch surface: landing, pricing, questions, legal, the name | merged | `l5-launch` | `reports/L5.md` | 2026-11-29, `aacd5c4` |
| L6 | Final local gate and Anand's test checklist | merged (final full check and e2e not run, by Anand's decision) | `l6-final-gate` | `reports/L6.md` | 2026-11-29 |

## Phase 6: Production

Not started. Waits for Anand's word (A21).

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
| 2026-11-28 | P1-S2 reported "done with gaps": 38,538 open jobs from 431 companies, 0 of 442 boards failed, enrichment cost 8.34 US dollars; a second run made zero LLM calls; text search p95 89 ms on the full index; 320 real vectors on CPU at 21 jobs a minute. Merged as `cd542b7`; `make check` on the merged tree: 526 backend, 16 web tests pass |
| 2026-11-28 | Gaps carried from P1-S2: work mode is unknown on 38 percent of jobs (5 of 40 hand-checked were stated but missed); employment type is sometimes guessed; 38,211 jobs have no real vector until a GPU is available |
| 2026-11-28 | Wave 2 OpenAI spend: Jobs 8.34, People 0.25, Evals 0.64, Match engine 2.32, total 11.55 of the 29 US dollar limit |
| 2026-11-28 | Real index copied to `elip_real` and migrated to head. P1-S7 brief written; session launched on its own copy |
| 2026-11-28 | Azure GPU quota (Anand approved the request): the request for 4 T4 vCPUs in Central India failed automatically. The limit is still 0 |
| 2026-11-28 | GPU attempts ended: Azure quota request rejected; the AWS keys Anand supplied are blocked from EC2 by their organization's policy. Nothing was created or charged |
| 2026-11-28 | Anand decided: OpenAI `text-embedding-3-small` for embeddings (A17) and a hard 50 US dollar total for OpenAI (A18). P1-S7 instructed to add the provider, the shared spend ledger and guard, and to embed the full index |
| 2026-11-28 | Anand asked to move faster. Four Phase 2 backend sessions launched in parallel with P1-S7 (B33) |
| 2026-11-28 | P2-S1 Memory reported "done, real measurement pending" (49 tests, 71-case golden set, 0 spend). Held until the budget guard is on main |
| 2026-11-28 | P2-S4 Digest reported "done" (0 spend). Merged; `make check` on the merged tree: 550 backend, 16 web tests pass. Its change requests (a dismissed-matches function in matching, a profile listing in people, email settings in one place) go to P2-S8 |
| 2026-11-28 | P2-S3 Resume tailoring reported; held for its real measurement like P2-S1 |
| 2026-11-28 | P1-S7 reported "done with gaps". Orchestrator review: `make check` on the merged tree 567 backend and 16 web tests, `make e2e` 4 browser tests, real-run screenshots checked. One seam fixed at merge (Digest routes use the function-scoped session). Merged as `d0de202`. Spend 0.72 US dollars |
| 2026-11-28 | Full index embedded: 38,538 jobs on `openai/text-embedding-3-small` for 0.098 US dollars. Budget guard live; ledger total 12.27, stop line 45 |
| 2026-11-28 | Real run for one person (Bengaluru, no fintech, remote or hybrid only): 17 kept, 19 set aside, 0 dealbreakers broken, 37.8 s, 0.21 US dollars. Quality issues for P1-S8: jobs in other cities kept despite "will not relocate", one company taking 6 of 17 places, labels too conservative |
| 2026-11-28 | `elip_real` and `elip_dev` now hold the embedded index. The Postgres server crashed once during a database drop and recovered by itself; nothing was lost |
| 2026-11-28 | Memory, Resume tailoring and Candidate agent sessions woken for real measurements. P1-S8 and P2-S5 briefs written and sessions launched |
| 2026-11-28 | P2-S3 Resume tailoring: real run passes every threshold on 24 drafts (0 ungrounded facts, 0.47 US dollars). Merged as `7f3c92b`; 595 backend tests pass |
| 2026-11-28 | P2-S1 Memory: real run passes after one fix (0.01 US dollars). P2-S6 Candidate agent: 33 of 34 eval cases pass (0.43 US dollars). Merged together on `integrate-p2`: 675 pass, 1 fails (a test that assumed tailoring did not exist). P2-S6 returned to fix it and to rerun its conversations with real memory |
| 2026-11-28 | P2-S5 Settings and privacy reported "done" (0 spend). Merged; 603 backend, 16 web and 7 browser tests pass. Decisions B34 to B37 follow from its report |
| 2026-11-28 | P2-S6 came back integrated with real memory and tailoring: four real conversations, preference rows created, replaced and closed correctly, no invented job facts (0.60 US dollars this round). Merged with P2-S1; 686 backend, 16 web and 7 browser tests pass on main |
| 2026-11-28 | For P2-S8: memory stores one statement under two dimensions and repeats the "noted" line; a work-mode statement stored as `other`; the agent calls `remember` on almost every turn; the first interview skips "what next" when rules exist |
| 2026-11-28 | P2-S7 Chat and tailoring screens launched on a copy of the real index |
| 2026-11-28 | P1-S8 Match quality reported "done" (5.13 US dollars). Orchestrator re-ran both evals from cached replies: `match` on golden set v2 passes every threshold (status accuracy 0.95, label accuracy 0.83, 0 hard failures), `resume_parsing` v2 passes. Merged as `da19caf`; 720 backend, 16 web and 7 browser tests pass |
| 2026-11-28 | **Phase 1 gate passed.** A person can sign in, upload a resume, set rules, and see explained matches from 38,538 real jobs with the set-aside reasons; quality is measured and passes |
| 2026-11-28 | Known match weaknesses carried to P2-S8: labels one step low (strong fit recall 3 of 13), neighbouring job functions kept as stretches, postings marked only "Remoto" kept for people elsewhere |
| 2026-11-28 | `elip_real` and `elip_dev` replaced with the P1-S8 database (work mode known on 25,513 jobs, 179 kept matches for 8 people). P2-S8 brief written and session launched |
| 2026-11-28 | P2-S7 reported "done" (0.07 US dollars): chat with real streaming (a gzip buffering bug found and fixed on the real run), tailoring review, 10 browser tests. Merged; 720 backend, 36 web and 10 browser tests pass on main after clearing stale `.next` files |
| 2026-11-28 | For P2-S9: numbered lists in chat all render as "1."; a hydration warning on the chat input's caret style; new list endpoints for tailored resumes and applications; the memory note should survive a reload; fake replies for agent, memory and tailoring so e2e needs no browser scripting |
| 2026-11-28 | B38: screenshots regenerated by every `make e2e` run are untracked; real-run screenshots stay in git |
| 2026-11-28 | Anand's first live test (chat as Asha Rao): match cards rendered well, then the agent repeated the list as a Markdown table shown as raw pipes. P2-S8 told to change the agent prompt (plain prose, no tables, no re-listing what cards show). P2-S9 to make the chat renderer handle tables and numbered lists properly |
| 2026-11-29 | P2-S8 reported "done with gaps" (2.61 US dollars): memory 79 of 79, agent no longer calls `remember` needlessly, judge v5 keeps no ruled-out job, real digest sent. Gaps: strong fit recall 3 of 13 unchanged; 11 jobs over-ruled-out on a too-wide function rule. Merged as `2b1e968`; 758 backend, 36 web and 10 browser tests pass |
| 2026-11-29 | A19: Anand handed every decision to the orchestrator. B39 resolves the hire-record question. P2-S10 added for the judge gaps (3 US dollar limit, hold-out set) |
| 2026-11-29 | Launched P2-S9, P2-S10, P3-S1 and P3-S2. `elip_real` and `elip_dev` replaced with the P2-S8 database; old session databases dropped |
| 2026-11-29 | P3-S1 reported "done" in about 15 minutes (26 tests, no spend). Merged as `717a2eb`; 783 backend and 36 web tests pass |
| 2026-11-29 | P2-S10 reported "blocked on the final full run": its permission check refused the command. The orchestrator ran it (1.11 US dollars): every threshold passes; status accuracy 0.98 (v5 0.94), label accuracy 0.84 (0.82), strong fit 8 of 13 (3), labellers-kept-judge-ruled-out 3 (11), ruled-out-kept 0. Hold-out of 25: status 0.96 (same as v5), label 0.72 (v5 0.80). Merged. Known issue for P4-S3: v6 over-labels, 9 "fit" pairs called "strong fit" |
| 2026-11-29 | Correction: the 1.29 US dollars the orchestrator read as a wasted baseline run was the session's three planned subset runs. Total for P2-S10: 2.39 |
| 2026-11-29 | P3-S3 and P3-S5 launched |
| 2026-11-29 | P3-S2 reported "done" (0.16 US dollars): roles, shortlists in 7 to 14 s, and a guard that removed 4 private salary-floor leaks from judge text before a company reads it. Returned once to adopt P3-S1's access check. Merged as `0242848`; 827 backend and 36 web tests pass |
| 2026-11-29 | P3-S3 reported "done" (no spend): introductions with the contact-details gate. Its branch contained main; merged as `897d5e6` |
| 2026-11-29 | P3-S5 reported "done" (no spend): fees, invoices, refunds, claims, ledger, anonymised hires. Returned to integrate with introductions and roles |
| 2026-11-29 | P2-S9 reported "done" (0.38 US dollars): the full candidate walk-through passed in a real browser; five bugs found and fixed. Returned to integrate with main. Rough edges logged for Phase 4: thin results for some profiles, a country-wide on-site job kept with a check, memory splitting one sentence into several rules, no "I will tell you when the search is done" |
| 2026-11-29 | B43: company-facing explanations are generated separately from the candidate-facing judge text (P3-S6). P3-S6 launched |
| 2026-11-29 | Anand asked for the code on GitHub. History scanned for secrets (none found), then `main` pushed to `github.com/anand9125/elip.yc`, which is public. A20 replaces A10: `main` is pushed after every merge |
| 2026-11-29 | P2-S9 integrated with main cleanly (833 backend, 48 web, 10 browser tests). Merged as `e8f8781` and pushed. **Phase 2 gate passed:** the candidate side works end to end, proven by a real walk-through from sign-in to account deletion |
| 2026-11-29 | P3-S7 (company screens) and P3-S4 (hosted applications and public job pages, backend) launched |
| 2026-11-29 | A21: Anand decided local first. The remaining work is re-cut (B44): Phase 3, then Phase 4-local "Complete and polished" (L1 to L6), then production only on Anand's word |
| 2026-11-29 | P3-S5 integrated (hires on the real introductions module, B39 anonymisation). Merged and pushed; 860 backend and 48 web tests pass on main |
| 2026-11-29 | P3-S6 reported "done with gaps" (0.75 US dollars): 0 private leaks on real calls; company explanations pass every threshold; the agent chose the right tool in 34 of 34 cases, never published unasked, refused all discriminatory filters. Returned once; fixed an invented date (prompt v3) and the grader's view of shareable wants. Merged and pushed |
| 2026-11-29 | P3-S4 reported "done" (no spend): public job pages and hosted applications. Returned to integrate with hires and to close the double application path |
| 2026-11-29 | P3-S7 reported "done" (no spend): company screens and candidate introduction pages; a test proves no company page shows a name or contact details before acceptance. Merged as `fbef33c`; 901 backend, 70 web and 12 browser tests pass |
| 2026-11-29 | P3-S4 integrated twice (main moved under it) and merged; 927 backend and 70 web tests on its branch, which contained main. Hosted jobs now take applications through one path only |
| 2026-11-29 | P3-S8 launched: second web pass, admin console, public job page, the reported gaps, and the Phase 3 gate walk-through |
| 2026-11-29 | B47 to B49 recorded. L1, L2 and L5 launched beside P3-S8. Working public name: Kith |
| 2026-11-29 | Anand asked to go as fast as possible. L3 launched now, beside P3-S8, L1, L2 and L5 (five sessions; Chrome closed and the dev app stopped to make room) |
| 2026-11-29 | L5 reported "done with gaps" and merged as `aacd5c4`: six public pages, the name Kith. It found the product calling itself by the reference product's name in agent prompts, invoices and email sign-offs; P3-S8 fixed that |
| 2026-11-29 | L1 reported "done". Orchestrator check on main: 949 backend and 77 web tests pass, but 13 of 23 browser tests fail (they read the sign-in code from the API log; L1 moved development email to the mail inbox). Not merged; returned with three fixes. Process change: every merge runs `make e2e` and reads its exit code |
| 2026-11-29 | P3-S8 reported "done with gaps" (0.30 US dollars): the whole company journey passed a real walk-through, from an access request to an anonymised hire after account deletion. Returned to merge main (L5) |
| 2026-11-29 | **Paused for shutdown at Anand's request.** The four running sessions were interrupted and their work saved as WIP commits on their branches; tmux sessions closed; containers stopped cleanly. Spend 28.99 US dollars. `RESUME.md` holds the exact state and the first steps |
| 2026-11-29 | Resumed after the shutdown. All four paused sessions continued from their saved work and reported |
| 2026-11-29 | L1 merged as `8f4eff7` (23 browser tests, exit 0, re-run by the orchestrator). `make infra` now works in a shell with a dead `DOCKER_HOST` |
| 2026-11-29 | L2 reported "done with gaps" (3.19 US dollars): over-rating 12 to 4, label accuracy 0.82 to 0.86 (hold-out 0.72 to 0.76), B47 implemented, 13 boards and 659 jobs added, memory and agent suites pass. Merged as `6be91ad`: 980 backend, 77 web, 23 browser tests, both exit codes 0. `elip_real` and `elip_dev` now hold 39,197 jobs |
| 2026-11-29 | P3-S8 integrated with L5 and merged as `58c7167` on top of L1 and L2 (one conflict: two versions of `candidate.v3.md`; kept L2's text with the product-name placeholder): 999 backend, 82 web, 24 browser tests, both exit codes 0. **Phase 3 gate passed** |
| 2026-11-29 | L3 reported "done with gaps" (no spend): 17 findings fixed (2 high, both cost abuse), 217 security tests, `docs/SECURITY.md`. Returned to merge main and apply B50 |
| 2026-11-29 | Postgres crashed a second time on dropping `elip_dev`; B51 replaces that operation. L4 launched (B52) |
| 2026-11-29 | L3 integrated with main (one more finding, F18: editing an open role is a paid shortlist rebuild, now limited; B50 applied; 128 routes in the access walk). Merged and pushed; the orchestrator re-ran `make e2e` (24 passed, exit 0) and the security suite (226 passed, exit 0) |
| 2026-11-29 | L4 reported "done with gaps" (no spend): 242 findings before, 0 serious accessibility findings, 0 console errors and 0 layout problems after, on 44 screens; 13 emails on one layout; three kinds of email had dead links, fixed. Its session could not merge main (permission refused), so the orchestrator did: one import conflict, API client regenerated |
| 2026-11-29 | The merged tree failed one test, by design: the L3 access walk flagged two routes L4 added with no access rule. Rules added (owner-only invitation revoke; admin-only claim evidence); the walk proves both. Security suite 228 passed, `make e2e` 33 passed, both exit 0. Merged and pushed |
| 2026-11-29 | Anand asked whether enough has been done. Orchestrator recommended finishing with L6 (README, test checklist, fresh-clone setup) and asked him to choose |
| 2026-11-29 | Anand said to go ahead. L6 launched |
| 2026-11-29 | L6 passed both real walk-throughs and wrote the README and Anand's checklist; found and fixed five bugs on its branch. It overspent: 2.37 against a 2.00 limit, from eval cache misses (1.08) and periodic digests that `WORKER_PERIODIC=false` failed to pause (0.70). Told to make no further paid calls |
| 2026-11-29 | The orchestrator started the app on main for Anand with `make demo`. The digest tick ran three paid match searches for sample people before and after a restart meant to pause it: 0.70 US dollars. One queued digest task cancelled. Cause: the pause setting does not work on main (fixed on the L6 branch) |
| 2026-11-29 | **Paused at Anand's request.** L6 saved as a WIP commit on its branch; sessions closed; app and containers stopped. Spend 32.06 US dollars. `RESUME.md` rewritten with the exact state |
| 2026-11-29 | Anand decided to skip the rerun of L6's final checks and asked for the digest fix and the merge. L6 added: the morning-digest tick is off in development unless `DIGEST_TICK_ENABLED=true`. Merged; the orchestrator ran `make lint` on the merged tree (exit 0). Last completed full runs: `make check` at L6 commit `55cdfa4` (1,261 backend, 92 web tests); `make e2e` at the L4 merge (33 tests) |
| 2026-11-29 | A22: Anand does not want Claude listed as a contributor. No commit carries an attribution line from here on; the history is rewritten once to remove the existing lines, and force-pushed (a backup bundle is kept outside the repository) |
