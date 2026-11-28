# Phase 1: Core engine

**Gate:** a person signs in, uploads a resume, sets a few preferences and
dealbreakers in a simple form, and sees explained matches drawn from real,
live jobs in the browser, with the ruled-out jobs and their reasons.

No chat agent in this phase. Preferences come from a form so the engine can
be proven on its own. The agent is Phase 2.

```
            ┌──► S2 Jobs ───────────┐
            ├──► S3 People ─────────┤
S1 ─────────┼──► S4 Evals ──────────┼──► S7 Integration ──► GATE
Foundation  ├──► S5 Auth + web ─────┤
            └──► S6 Match engine ───┘
  solo            5 in parallel            solo
```

---

## P1-S1 Foundation (solo)

Everything the parallel steps stand on. One session, done first.

**Owns:** the whole repository, once.

**Builds**
- Repository skeleton exactly as in `01-architecture.md`, root `CLAUDE.md`,
  `Makefile`, `docker-compose.yml` (Postgres with pgvector, API, worker,
  web, and the TEI embedding server on its CPU image).
- `backend/app/core`: config, async database session, ids, errors, logging,
  the job queue and a worker entry point, a health endpoint.
- The full schema from `01-architecture.md` as SQLAlchemy models and one
  Alembic migration, with the vector and full-text indexes.
- `backend/app/contracts`: Pydantic types for profile, preference, job,
  match and the judge's output, plus the `service.py` function signatures of
  every module as stubs that raise `NotImplementedError`.
- `backend/app/llm`: a working gateway with three calls (chat, structured
  output, embeddings), retries, timeouts, and a row in `llm_calls` per call.
  Chat and structured output go to OpenAI. Embeddings go to the TEI server
  with the `interactive` and `bulk` lanes, batching, dedupe by content hash
  and backoff on 429, as described under "Embeddings" in
  `01-architecture.md`.
  A fake provider for tests so the suite runs without keys.
- `backend/fixtures`: about 300 realistic sample jobs, 12 sample resumes
  (PDF and DOCX) with expected profiles, and 12 preference sets.
- `make seed` loads the fixtures.
- `web/`: a Next.js app that builds, with Tailwind, shadcn/ui and a generated
  API client.
- Checks: `ruff`, `mypy`, `pytest`, `eslint`, `tsc`, and a CI workflow file.

**Acceptance**
- `make up` starts everything; the health endpoint answers.
- `make lint` and `make test` pass on a clean clone.
- `make seed` loads the fixtures; the row counts are printed.
- The migration applies to an empty database and rolls back cleanly.

---

## P1-S2 Jobs

**Owns:** `backend/app/jobs`, `backend/tests/jobs`, `backend/fixtures/jobs`.

**Builds**
- Connectors for the public job-board APIs of Greenhouse, Lever and Ashby,
  behind one connector interface so more sources are a new file.
- A seed list of companies and board tokens, weighted towards India and
  remote-friendly employers, and a way to add to it.
- Cleanup: HTML to text, then a structured-output call that fills seniority,
  work mode, locations and country codes, salary, industry, skills and a
  short summary. Skipped when the content hash has not changed.
- Dedupe across sources; lifecycle (`first_seen`, `last_seen`, `closed_at`);
  a job missing from its board on two runs in a row is closed.
- Embeddings through the `bulk` lane from the compact job text, and the
  full-text vector; both recomputed only on content change.
- A scheduled refresh task and `ingest_runs` records.
- `jobs.service`: hybrid search (vector plus full-text) with filters, and
  fetch by id.
- Reuse what is useful from `/home/anand/Dev/matchwise` (read only).

**Acceptance**
- A full run ingests at least 20,000 open jobs from at least 300 companies.
- A second run right after it makes no cleanup or embedding calls.
- A job removed from a mocked board is closed after two runs.
- The cleanup eval on 50 hand-labelled jobs meets the threshold set in S4,
  or the report gives the numbers and the misses.
- Hybrid search answers in under 300 ms at that index size.

---

## P1-S3 People

**Owns:** `backend/app/people`, `backend/tests/people`,
`backend/fixtures/resumes`.

**Builds**
- Resume upload (PDF and DOCX), stored through the file interface.
- Text extraction, then a structured-output call into the profile contract:
  experiences, education, skills, summary, seniority, location.
- Grounding check: every extracted fact must be traceable to the resume
  text; anything that is not is dropped and logged.
- Profile embedding, recomputed when the profile changes.
- Preferences: create, close and list, following the "never overwrite" rule.
- Visibility and employer blocks, and the one function every other module
  must use to read a profile on behalf of a company.
- Profile and preferences API, and `people.service`.

**Acceptance**
- All 12 fixture resumes parse into valid profiles; field accuracy against
  the expected profiles is reported.
- No invented employers, titles or dates on the fixture set.
- Changing a preference leaves the old row closed and linked to the new one.
- A hidden or blocked profile is not returned by the company-facing read.

---

## P1-S4 Evals and LLM operations

**Owns:** `backend/app/evals`, `backend/tests/evals`,
`backend/fixtures/golden`, and the cost and caching parts of
`backend/app/llm` listed in its brief.

**Builds**
- An eval runner: `make eval suite=<name>` reads a versioned dataset, runs
  the target, scores it, and stores `eval_runs` and `eval_results`.
- Scorers: exact and field-level match for extraction; an LLM judge with a
  written rubric for match quality; a grounding check for reasons.
- Golden sets: 50 labelled jobs (for S2), 12 labelled resumes (for S3), and
  60 profile-and-job pairs labelled `strong_fit`, `fit`, `stretch` or
  `ruled_out` with the reason (for S6).
- Thresholds for each suite, written into the suite's config.
- A prompt registry: prompts as versioned files, the version stored on every
  call.
- Response caching by request hash, and a cost report per purpose and day.

**Acceptance**
- `make eval suite=match` runs end to end against a stub target and prints a
  table of metrics.
- Running the same suite twice gives the same dataset version and comparable
  rows.
- The cost report matches the sum of `llm_calls` for a test run.

---

## P1-S5 Auth and web shell

**Owns:** `backend/app/core/auth*`, `backend/tests/auth`, `web/` except the
generated client.

**Builds**
- Email one-time-code sign-in and Google sign-in; sessions as secure
  cookies; sign-out; rate limits on code requests and attempts.
- An email interface with a console implementation for development.
- The current-user dependency and the ownership helpers other modules use.
- Web: sign-in page, the signed-in app shell (navigation, routes for chat,
  matches, resume and settings, each with a real empty state), design
  tokens, loading and error states, mobile layout.
- A Playwright test that signs in with a one-time code.

**Acceptance**
- Sign-in works in the browser with a code read from the dev console log.
- An expired or reused code is refused; the sixth wrong attempt locks the
  code.
- A signed-out request to a protected route gets 401; the shell redirects to
  sign-in and back.
- The Playwright test passes.

---

## P1-S6 Match engine v1

**Owns:** `backend/app/matching`, `backend/tests/matching`.

Built against the fixtures and the contracts, so it does not wait for S2
and S3.

**Builds**
- Stage 1: dealbreakers compiled to SQL filters; closed jobs and blocked
  employers removed. A sample of what a dealbreaker removed is kept as
  `ruled_out`, with the preference that ruled it out.
- Stage 2: retrieval through `jobs.service` hybrid search, with a query
  built from the profile and the soft preferences.
- Stage 3: a cheap rerank down to about 30.
- Stage 4: the judge, a structured-output call that returns label, headline
  reason, reasons, gaps, to_check and appeal, and may rule a job out.
- Grounding: every reason must cite the profile or a stated preference; every
  gap must cite the job.
- Stage 5: store matches, history and the `match_runs` record with counts
  per stage, cost and duration.
- `matching.service.run_for_profile` and `run_for_job` (the reverse
  direction; same funnel, used in Phase 3).
- A background task and an on-demand API endpoint.

**Acceptance**
- A run on the fixtures stores kept and ruled-out matches with all fields.
- No kept match breaks a dealbreaker, on every fixture preference set.
- The match eval from S4 meets its threshold, or the report gives the
  numbers and the misses.
- Cost and duration per run are measured and reported.
- A second run with no changes makes no judge calls.

---

## P1-S7 Integration (solo)

**Owns:** cross-module wiring, `web/src/app` routes for this flow,
`backend/tests/e2e`.

**Builds**
- Replace fixture-backed paths with the real modules.
- Web: resume upload with progress, the parsed profile for review, a
  preferences form (dealbreakers and preferences), a "find matches" action
  with live progress, the match list with label, reason, gaps and to_check,
  and the ruled-out list with reasons.
- A Playwright test of the whole gate flow.
- A written walkthrough with screenshots.

**Acceptance: this is the Phase 1 gate**
- On a clean database with a real ingest: sign in, upload a real resume,
  add two dealbreakers and two preferences, run matching, and see explained
  matches from live jobs plus the ruled-out list.
- No kept match breaks a dealbreaker.
- The end-to-end test passes; `make lint`, `make test` and all three eval
  suites pass.
- Time from "find matches" to first result, and cost per run, are reported.
