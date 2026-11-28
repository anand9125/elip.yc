# Architecture

## First principles

The **match** is the core object: a claim that one person and one job fit,
with reasons. Chat, resume upload and role intake are inputs to a match. The
digest, the shortlist, the tailored resume and the introduction are outputs
of one. A match is symmetric: "this job fits Asha" and "Asha fits this job"
are one record seen from two sides. We build one engine with two views.

Seven truths shape everything below.

1. **A match is only as good as what we know.** Resumes say what someone did,
   not what they want. Titles hide the real work. Both sides need a
   conversation and a memory.
2. **Dealbreakers and preferences are different things, and both change.**
   A dealbreaker is a hard rule. A preference is a lean. They are stored
   separately, with history.
3. **Jobs go stale fast.** Every job has a lifecycle: first seen, last seen,
   closed. A closed job is never recommended.
4. **An LLM cannot read every job for every person.** Cost forces a funnel:
   SQL filters over everything, embedding search down to hundreds, LLM
   judgment on tens, written reasons for the few that survive.
5. **Every decision carries its reason.** Kept, ruled out, unverified: all
   stored, so they can be shown and audited.
6. **Nothing without consent, nothing invented.** A tailored resume only
   rephrases what is true. Nothing is sent without approval. Contact details
   move only after both sides agree.
7. **What is not measured does not improve.** Evals and user feedback exist
   from the first phase.

## The six systems

| System | Owns | Backend module |
|---|---|---|
| **People** | Resume parsing, profile, memory of wants and dealbreakers | `people` |
| **Jobs** | Ingestion, cleanup, dedupe, freshness, search index | `jobs` |
| **Match engine** | The funnel, in both directions | `matching` |
| **Agent** | Conversations for candidates and companies, tools | `agent` |
| **Delivery** | Digest, tailored resume, applications, introductions, hires | `delivery`, `companies` |
| **Trust and quality** | Evals, audit trail, privacy controls, feedback | `evals`, `core` |

A module talks to another module only through that module's `service.py`
functions and the shared contracts. It never reads another module's tables
directly. This rule is what makes parallel sessions safe.

## Stack

| Layer | Choice |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic v2, managed with `uv` |
| Database | Postgres 16 with `pgvector` (vectors) and full-text search |
| ORM and migrations | SQLAlchemy 2 (async) and Alembic |
| Background work | A Postgres-backed job queue (Procrastinate) with a worker process |
| LLM access | One internal gateway module; OpenAI for chat and structured output; provider and models are config |
| Embeddings | Self-hosted: TEI serving `Qwen/Qwen3-Embedding-0.6B`, 768 dimensions, behind the same gateway |
| Frontend | Next.js (App Router), TypeScript, Tailwind, shadcn/ui, `pnpm` |
| API contract | OpenAPI from FastAPI; the web client is generated from it |
| Chat transport | Server-sent events for streaming |
| Auth | Email one-time code and Google sign-in, sessions owned by our backend |
| Email | A transactional email provider behind one small interface |
| Files | S3-compatible object storage; local disk in development |
| Local run | Docker Compose: Postgres, API, worker, web |
| Checks | `ruff`, `mypy`, `pytest`; `eslint`, `tsc`, Playwright for end-to-end |

One backend, one database, one worker pool, one embedding server. No
microservices.

## Repository layout

```
elip-yc/
  CLAUDE.md                  rules every worker session follows
  Makefile                   up, test, lint, eval, seed
  docker-compose.yml
  architect/                 this plan (orchestrator-owned)
  backend/
    pyproject.toml
    alembic/                 migrations (orchestrator re-orders on merge)
    app/
      main.py                app factory, router mounting
      core/                  config, db, auth, queue, errors, logging, ids
      contracts/             Pydantic schemas shared across modules
      llm/                   the gateway: chat, structured output, embeddings
      people/                api.py, service.py, models.py, ...
      jobs/
      matching/
      agent/
      delivery/
      companies/
      evals/
    tests/                   mirrors app/
    fixtures/                sample jobs, resumes, profiles, golden sets
  web/
    src/app/                 routes
    src/components/
    src/lib/api/             generated client
```

Each backend module has the same shape: `api.py` (routes), `service.py`
(the only public entry point for other modules), `models.py` (tables),
`tasks.py` (background jobs), and its tests under `backend/tests/<module>/`.

## Data model

All tables have `id` (UUIDv7), `created_at`, `updated_at`. Names are final
unless `02-decisions.md` records a change.

### Identity

- **users**: email, name, role (`candidate`, `company_member`, `admin`).
- **auth_identities**: user, provider (`email_otp`, `google`), subject.
- **sessions**: user, token hash, expiry.
- **otp_codes**: email, code hash, expiry, attempts.

### People

- **profiles**: user, headline, summary, years of experience, current title,
  current company, location, country, work-authorisation notes,
  visibility (`visible`, `hidden`), embedding.
- **profile_experiences**: profile, company, title, start, end, bullets.
- **profile_education**, **profile_skills**: the obvious fields.
- **resumes**: profile, file key, parsed text, parsed JSON, is_primary.
- **preferences**: profile, kind (`dealbreaker`, `preference`), dimension
  (`industry`, `work_mode`, `location`, `seniority`, `salary`, `role_type`,
  `company_size`, `other`), operator, value, weight, statement (the person's
  own words), source message, active, superseded_by.
  A change never overwrites a row. It closes the old row and adds a new one.
- **employer_blocks**: profile, company domain. Hides the profile from that
  employer.

### Jobs

- **companies**: name, domain, logo, industry, size, is_customer.
- **job_sources**: company, kind (`greenhouse`, `lever`, `ashby`, `hosted`),
  board token, last run, status.
- **jobs**: company, source, external id, url, title, description (text),
  locations, country codes, work mode (`remote`, `hybrid`, `onsite`),
  seniority, employment type, salary min, max and currency, industry,
  skills, summary, content hash, embedding (`vector(768)`), embedding
  model and version, full-text vector,
  first_seen, last_seen, closed_at, origin (`public`, `hosted`).
  A `hosted` job is one a customer company added through the product.
- **ingest_runs**: source, started, finished, fetched, upserted, closed, error.

### Matching

- **match_runs**: subject kind (`profile` or `job`), subject id, trigger
  (`daily`, `on_demand`, `preference_change`), counts per funnel stage,
  cost, duration.
- **matches**: profile, job, run, status (`kept`, `ruled_out`), label
  (`strong_fit`, `fit`, `stretch`), score, headline reason, reasons (list),
  gaps (list), to_check (list), appeal (why the role might appeal to the
  person; used on the company side), ruled_out_by (preference id),
  ruled_out_reason. Unique on (profile, job); a new run updates the row and
  keeps the old version in **match_history**.
- **match_feedback**: match, actor, action (`saved`, `dismissed`, `applied`,
  `not_for_me`), reason text.

### Agent

- **conversations**: user, side (`candidate`, `company`), subject (profile
  or role), title.
- **messages**: conversation, role, content, tool calls, tool results,
  attachments, token counts.
- **memory_events**: conversation, message, what was learned, which
  preference rows it created or closed. This is the audit trail of memory.

### Delivery

- **digests**: profile, date, match ids, status (`sent`, `empty`, `failed`).
- **notifications**: user, kind, payload, read_at.
- **tailored_resumes**: profile, job, base resume, edits (list of
  `{section, before, after, reason}`), status (`draft`, `approved`,
  `rejected`), file key.
- **applications**: profile, job, tailored resume, channel (`hosted`,
  `external`), status.

### Companies

- **organizations**: name, domain, access (`pending`, `approved`).
- **org_members**: organization, user, role.
- **roles**: organization, raw description, structured role, linked job
  (a hosted `jobs` row, so the engine treats it like any other job), status.
- **shortlists**: role, run, entries (match ids in order).
- **introductions**: role, profile, match, requested_by,
  status (`requested`, `accepted`, `declined`, `expired`), decided_at.
  Contact details are readable only when status is `accepted`.
- **hires**: introduction, offer signed date, start date, base salary,
  currency, fee amount, invoice due date, refund deadline,
  status (`reported`, `invoiced`, `paid`, `refunded`, `waived_prior_contact`).

### Quality

- **llm_calls**: purpose, model, prompt version, tokens, cost, latency,
  status, request hash. Every LLM call writes one row.
- **eval_runs**, **eval_results**: suite, dataset version, prompt version,
  metric values.
- **audit_log**: actor, action, entity, before, after.

## The match funnel

```
profile + active preferences
        │
        ▼
1. Hard filter (SQL)       dealbreakers → WHERE clauses; open jobs only;
                           blocked employers removed
        │  hundreds of thousands → tens of thousands
        ▼
2. Retrieval               vector similarity + full-text, merged
        │  → top ~200
        ▼
3. Cheap rerank            small model or scoring rules → top ~30
        │
        ▼
4. Judge (LLM, structured) label, reasons, gaps, to_check, appeal;
                           may still rule a job out, with the reason
        │  → a few kept
        ▼
5. Store                   kept and ruled-out rows, with reasons
```

Jobs removed at step 1 by a dealbreaker are sampled and stored as
`ruled_out` so the person can see what was set aside and why. The company
side runs the same funnel with a role as the subject and profiles as the
candidates.

## Embeddings

The setup follows Libra's production design
(`/home/anand/Libra/Libra-AI`, ADRs 0029 to 0034, `K8S-KT.md`).

- **Server:** Hugging Face Text Embeddings Inference (TEI) serving
  `Qwen/Qwen3-Embedding-0.6B`. The model is 1024-dimensional; we ask TEI for
  768 and store `vector(768)`.
- **Prefixes:** `search_document:` for stored text (jobs, profiles),
  `search_query:` for searches.
- **Two lanes** in `app/llm`:
  - `interactive`: search queries and a profile right after upload. Small
    batches, low latency, reserved capacity.
  - `bulk`: job ingestion and backfills. Large batches, may wait, backs off
    on a 429 from the server.
- **Scheduler:** requests are batched, deduplicated by content hash, and
  admitted with a bound, so pressure is visible as metrics (queued tokens,
  oldest wait).
- **Compatibility:** each vector row stores model, dimension and prompt
  version. A model change is a backfill into a new column, then a switch.
- **What we embed:** every open job (the bulk of the volume), every
  profile, and each search query.

## Built for scale

The design target is a large user base and a job index in the millions.

| Concern | How the design handles it |
|---|---|
| Daily matching for every user | Per-user tasks on the queue, spread across the morning by time zone; workers scale horizontally; a run is skipped when neither the profile, the preferences nor the candidate jobs changed |
| LLM cost per user | The funnel: only about 30 jobs reach the judge; judged pairs are cached by (profile version, job content hash) |
| Vector search size | pgvector HNSW with filters applied first; `halfvec` storage when the index grows; `jobs.service` hides the store, so a dedicated vector database is a swap inside one module |
| Ingestion bursts | The bulk embedding lane with backpressure; embedding replicas scale on queue pressure |
| Read load | Stateless API behind a load balancer; read replicas for search |
| Hot paths | Sessions, rate limits and judge results are cached |
| Failures | Idempotent tasks with retries and a dead-letter state; every external call has a timeout |
| Data growth | Closed jobs and old match history move to cold partitions |
| Multi-country | Country and currency are fields on jobs and profiles from day one |
| Observability | Metrics, structured logs and a cost row for every LLM and embedding call |

Phase 1 runs all of this on one machine with Docker Compose. The interfaces
are the scalable ones from the start, so scaling later means adding
capacity, not rewriting modules.

## Rules every module follows

- Every LLM and embedding call goes through `app/llm`. No module imports a
  provider SDK or calls the embedding server directly.
- Every LLM output that feeds the database is a validated structured output.
- Prompts live in files with a version; the version is stored on the call.
- Every background job is idempotent and safe to retry.
- Every list endpoint is paginated. Every write endpoint checks ownership.
- Nothing about a candidate reaches a company without passing the visibility
  and block checks in `people.service`.
