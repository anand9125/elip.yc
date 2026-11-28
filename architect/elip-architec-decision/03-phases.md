# Phases

Five phases. Each ends at a gate: a thing a person can actually do in the
running product. A phase is not finished until its gate passes.

| Phase | Name | Gate |
|---|---|---|
| 1 | Core engine | Upload a resume, set preferences, and see explained matches from real live jobs in the browser |
| 2 | Candidate product | Talk to the agent, get a morning digest, see what was ruled out, approve a tailored resume |
| 3 | Company product | Add a role by talking, get a shortlist, request an introduction, record a hire |
| 4 | Production | Deployed, monitored, eval gates in CI, security reviewed, cost per user known |
| 5 | Launch surface | Landing pages, pricing, legal pages, public job pages, onboarding polish |

Step ids are `P<phase>-S<step>`. "Wave" means steps that run at the same
time. A step with "solo" runs alone because others depend on it.

## Phase 1: Core engine

Detail: `phases/phase-1.md`.

| Wave | Step | What | Depends on |
|---|---|---|---|
| 1 | P1-S1 | Foundation: repo, schema, gateway, fixtures, checks (solo) | none |
| 2 | P1-S2 | Jobs: ingestion, cleanup, freshness, index | S1 |
| 2 | P1-S3 | People: resume → profile, preferences API | S1 |
| 2 | P1-S4 | Evals and LLM operations | S1 |
| 2 | P1-S5 | Auth and web shell | S1 |
| 2 | P1-S6 | Match engine v1, built on fixtures | S1 |
| 3 | P1-S7 | Integration: real data end to end, in the browser (solo) | S2–S6 |

Five sessions run in parallel in wave 2.

## Phase 2: Candidate product

| Wave | Step | What | Depends on |
|---|---|---|---|
| 1 | P2-S1 | Memory: extract preferences from conversation, history, conflicts | P1 |
| 1 | P2-S2 | Matches UI: cards, labels, reasons, gaps, ruled-out view, feedback | P1 |
| 1 | P2-S3 | Resume tailoring: grounded rewrite, diff, approve, PDF | P1 |
| 1 | P2-S4 | Digest: daily run per person, "none today", email, notifications | P1 |
| 1 | P2-S5 | Settings and privacy: hide profile, block employers, export, delete | P1 |
| 2 | P2-S6 | Candidate agent: streaming chat API, tools, onboarding interview | S1 |
| 2 | P2-S7 | Chat UI, including voice notes | S6 contract |
| 3 | P2-S8 | Integration and end-to-end tests (solo) | all |

S6 and S7 start together: S6 publishes the chat API contract first, S7
builds against it.

## Phase 3: Company product

| Wave | Step | What | Depends on |
|---|---|---|---|
| 1 | P3-S1 | Organizations, members, gated access | P2 |
| 1 | P3-S2 | Reverse matching: role → shortlist, with "why they might join" | P2 |
| 1 | P3-S3 | Introductions: request, candidate consent, contact reveal, emails | P2 |
| 1 | P3-S4 | Hosted applications and public job pages | P2 |
| 1 | P3-S5 | Hires and fees: 10% rule, refund window, prior contact, invoices | P2 |
| 2 | P3-S6 | Company agent: role intake by conversation | S1, S2 |
| 2 | P3-S7 | Company dashboard UI | S1–S5 contracts |
| 2 | P3-S8 | Internal admin console | S1 |
| 3 | P3-S9 | Integration and end-to-end tests (solo) | all |

## Phase 4: Production

| Wave | Step | What |
|---|---|---|
| 1 | P4-S1 | Deployment: images, CI/CD, environments, secrets, backups |
| 1 | P4-S2 | Observability: logs, metrics, traces, alerts |
| 1 | P4-S3 | Eval suites at scale and a regression gate in CI |
| 1 | P4-S4 | Security and privacy review: authorisation tests, rate limits, PII |
| 1 | P4-S5 | Performance and cost: load test, cost per daily run |
| 1 | P4-S6 | Ingestion scale-up: more sources, larger index |
| 2 | P4-S7 | Production launch check (solo) |

## Phase 5: Launch surface

| Wave | Step | What |
|---|---|---|
| 1 | P5-S1 | Landing pages: candidates, companies, pricing, questions |
| 1 | P5-S2 | Legal pages and consent: terms, privacy, cookies |
| 1 | P5-S3 | Onboarding polish and email design |
| 1 | P5-S4 | Public job pages, search-engine and agent-readable pages |
| 1 | P5-S5 | Product analytics |
| 2 | P5-S6 | Final walkthrough of every flow (solo) |

## How the phases connect

```
P1 engine ──► P2 candidate ──► P3 company ──► P4 production ──► P5 launch
     │              │                │
     └── evals ─────┴── feedback ────┴──► P4-S3 regression gate
```

Phase 4 steps S1 and S2 (deployment and observability) may be pulled forward
to run beside Phase 2 if sessions are free. The orchestrator decides that
when Phase 1 closes and records it in `02-decisions.md`.

Briefs for a phase are written when the phase before it reaches its gate, so
they reflect what was actually built.

## Re-cut of the remaining work (A21, B44, 2026-11-29)

Anand decided the product is completed and polished locally before any
production work. The remaining order is:

| Phase | Name | Gate |
|---|---|---|
| 3 | Company product | A company gets access, posts a role, gets a shortlist, is introduced, records a hire, in the browser |
| 4-local | Complete and polished | Every flow on both sides works, reads well and looks right on the local machine; Anand has a checklist to test it all |
| 6 | Production | Starts only when Anand says so: deployment, hosting, domain, real email provider, monitoring |

Phase 4-local steps:

| Step | What |
|---|---|
| L1 | Local operations: a mail inbox for all emails, scheduled jobs under `make dev`, `make demo` |
| L2 | Quality pass: match rough edges, memory, agent follow-through, measured with the evals |
| L3 | Security and privacy review, with tests |
| L4 | UI and UX pass across every screen, both sides |
| L5 | Launch surface: landing pages, pricing, questions, terms and privacy, the product name |
| L6 | Final local gate: both sides walked end to end, and a test checklist for Anand |

