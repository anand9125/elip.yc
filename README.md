# Kith (codename elip-yc)

An AI recruiter that works both sides of hiring.

- **Job seekers** upload a resume and tell an agent what they want and what
  they will never take. Each morning they get only the few jobs that fit, each
  with the reason, what is missing and what to check. Jobs that break one of
  their rules are set aside, and each shows the rule it broke. A resume can be
  rewritten for one role, with every edit shown as old line → new line and
  nothing used until the person approves it.
- **Companies** describe a role in plain words to a hiring assistant and get
  a shortlist, each person with why they fit and why the role might appeal to
  them. Neither side sees the other's contact details until both say yes.
- **Money:** candidates pay nothing. A company pays 10% of first-year base
  salary, only on a hire. Refund and prior-contact rules are tracked by the
  product.

The public name ("Kith") is one setting: `PRODUCT_NAME` in `.env`.

| Matches, with reasons | A company's shortlist | A tailored resume |
|---|---|---|
| ![Matches](docs/images/matches.png) | ![Shortlist](docs/images/shortlist.png) | ![Tailoring](docs/images/tailoring.png) |

## Run it locally

You need Docker, `uv`, `pnpm` (Node 22+) and `make`.

```sh
cp .env.example .env    # add OPENAI_API_KEY, or set LLM_PROVIDER=fake and EMBEDDING_PROVIDER=fake
make install infra db demo
make dev                # web http://localhost:3100
```

Sign in as any demo account (for example `asha@demo.example.com`). The
sign-in code is in the API log (the `email (console)` line), or in the real
mailbox when `EMAIL_PROVIDER=smtp` is set in `.env`. `make doctor` tells you in plain words
what is wrong.

- Full setup and reference: [`docs/LOCAL.md`](docs/LOCAL.md)
- Step-by-step test checklist: [`docs/TESTING.md`](docs/TESTING.md)
- Security model: [`docs/SECURITY.md`](docs/SECURITY.md)
- Deployment and CI: [`docs/DEPLOY.md`](docs/DEPLOY.md)

## Architecture in one page

```
 browser ── Next.js web app (web/) ── /api proxy ──┐
                                                   ▼
                     FastAPI API (backend/app/main.py)      queue worker (procrastinate)
                     ├── core       auth (email code, Google), sessions, email, audit, files
                     ├── people     resumes → structured profiles, privacy, blocks
                     ├── agent      candidate chat agent with tools; memory → preferences
                     ├── jobs       job index: Greenhouse/Lever/Ashby boards, enrichment, embeddings
                     ├── matching   retrieve → hard rules → rerank → LLM judge → explained matches
                     ├── delivery   morning digest, notifications, tailored resumes (diff + PDF)
                     ├── companies  orgs and access, roles by chat, shortlists, explanations,
                     │              introductions, hosted applications, hires, fees, invoices, refunds
                     ├── admin      approvals, refunds, invoices, spend, ingestion health
                     ├── llm        the only way to call a model: budget guard, cache, cost ledger
                     ├── evals      quality suites with versioned datasets
                     └── contracts  typed shapes shared between modules
                                                   ▼
                     Postgres 16 + pgvector (one database per session)   SMTP (email)
```

- Modules talk to each other only through their `service.py` and
  `app/contracts`. Every model call goes through `app/llm`, which checks the
  shared spend ledger against a hard budget.
- Rules a person states plainly (salary floor, work mode, industry, location)
  are applied in code. Free-text rules are applied by the judge model. Match
  quality is measured by eval suites (`make eval suite=all`), not judged by
  eye.
- `make check` is the gate (lint, types, about 950 backend tests including
  the security suite, web unit tests). `make e2e` runs Playwright over the
  whole product on the fake model provider.

## Where the plan and reports live

`architect/elip-architec-decision/`: start at its `README.md`. It holds the
context (`00-context.md`), the architecture, every decision
(`02-decisions.md`), the phases, one brief per build step (`briefs/`) and
one report per finished step (`reports/`). The final local gate is
`reports/L6.md`. Its screenshots are in `web/test-results/final-gate/`.
