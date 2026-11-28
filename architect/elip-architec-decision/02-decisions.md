# Decision log

Status values: `PROPOSED` (waiting for Anand), `DECIDED`, `SUPERSEDED`.
Owner is who made the call: `Anand` or `Orchestrator`.

The important decisions are made with Anand before building starts (section
A). After he signs off, the orchestrator makes every further decision alone
and records it in section B. Worker sessions never decide architecture; they
record local choices in their reports and the orchestrator copies anything
lasting into this file.

## A. Decisions for Anand's sign-off

| # | Decision | Proposal | Status |
|---|---|---|---|
| A1 | Scope | The full product, both sides, end to end | DECIDED (Anand, 2026-11-28) |
| A2 | Order | Core first; landing page and marketing surface last | DECIDED (Anand, 2026-11-28) |
| A3 | Way of working | One orchestrator session; each step built by its own separate session; parallel wherever steps are independent | DECIDED (Anand, 2026-11-28) |
| A4 | Backend language | Python (the language Elip's job posting names) | DECIDED (Anand, 2026-11-28) |
| A5 | Rest of the stack | FastAPI, Postgres 16 + pgvector, SQLAlchemy + Alembic, Postgres-backed queue, Next.js + TypeScript + Tailwind + shadcn/ui, Docker Compose | DECIDED (Anand, 2026-11-28) |
| A6 | Market | The same as Elip: no country limit. Jobs and users from anywhere; country and currency are fields everywhere | DECIDED (Anand, 2026-11-28) |
| A7 | LLM provider | OpenAI for chat and structured output. The gateway keeps the provider and models as config values | DECIDED (Anand, 2026-11-28) |
| A8 | Product name | Codename `elip-yc` in code; public name is one config value, chosen before Phase 5 | PROPOSED |
| A9 | The `matchwise` folder | It is a 257-line start on the jobs index from earlier today (Greenhouse, Lever and Ashby ingestion). Proposal: the Jobs step ports its useful parts; the folder itself is left untouched | DECIDED (Anand, 2026-11-28) |
| A10 | Code hosting | SUPERSEDED by A20. Local git only. No remote, no pushes. `make check` is the gate | SUPERSEDED |
| A11 | Production hosting | Decided at the start of Phase 4. Everything runs in Docker from day one, so the choice stays open | PROPOSED |
| A12 | How sessions are launched | The orchestrator starts each worker as its own Claude Code session in a named tmux window, in its own git worktree, pointed at its brief. Anand can attach to any of them. The orchestrator runs this through scripts in `architect/tools/`, with no human in the loop | DECIDED (Anand, 2026-11-28) |
| A13 | Embeddings | SUPERSEDED by A17 (same day). Our own self-hosted embedding model, served the way Libra does it. Not a paid embedding API | SUPERSEDED |
| A14 | Scale | Design as a product for a large user base, not a demo. See "Built for scale" in `01-architecture.md` | DECIDED (Anand, 2026-11-28) |
| A15 | GPU for the embedding server | A rented GPU running TEI; Anand provides it when bulk embedding starts. Code and config may be copied freely from Libra (never its secrets) | DECIDED (Anand, 2026-11-28) |
| A16 | Models | The orchestrator runs on Fable. Every worker session runs on Opus | DECIDED (Anand, 2026-11-28) |
| A17 | Embeddings | OpenAI `text-embedding-3-small` at 768 dimensions for every vector. No GPU. The self-hosted TEI path stays in the code as a switchable provider | DECIDED (Anand, 2026-11-28) |
| A18 | OpenAI budget | Total OpenAI spend for the whole project must never exceed 50 US dollars, not by one cent | DECIDED (Anand, 2026-11-28) |
| A19 | Who decides | From here on every decision is the orchestrator's, including ones previously held for Anand. The limit Anand set stays fixed: the 50 US dollar OpenAI ceiling (A18). Code hosting is A20 | DECIDED (Anand, 2026-11-28) |
| A20 | Code hosting | `main` is pushed to `github.com/anand9125/elip.yc` (a public repository Anand created). The orchestrator pushes `main` after every merge. Worker branches stay local | DECIDED (Anand, 2026-11-29) |

## B. Orchestrator decisions

| # | Date | Decision | Why |
|---|---|---|---|
| B1 | 2026-11-28 | One backend, one database, one worker; no microservices | Fewer moving parts is faster to build and more reliable at this size |
| B2 | 2026-11-28 | Modules talk only through `service.py` and `contracts/` | Lets sessions build modules in parallel without merge conflicts |
| B3 | 2026-11-28 | The foundation step creates the whole schema up front | Parallel sessions then share one fixed data model |
| B4 | 2026-11-28 | A customer role is stored as a `hosted` job | One engine serves both sides; no second matching path |
| B5 | 2026-11-28 | Preference changes add rows; they never overwrite | Memory needs history, and matches need to cite the rule that ruled them out |
| B6 | 2026-11-28 | The queue lives in Postgres | No extra service, and a job can be enqueued in the same transaction as the data it works on |
| B7 | 2026-11-28 | Every LLM call goes through `app/llm` and writes an `llm_calls` row | Cost, latency and prompt version are known for every output |
| B8 | 2026-11-28 | Evals are built in Phase 1, not after | Match quality needs numbers before the agent is built on top of it |
| B9 | 2026-11-28 | SUPERSEDED by A13 and B10. Embeddings use OpenAI `text-embedding-3-small` (1536 dimensions). We embed jobs, profiles and search queries. A job is embedded from a compact text (title, summary, skills, key requirements), not its full description, and only when its content hash changes | Jobs are the bulk of the volume; a compact text is cheaper and searches better than a long noisy description. The worker session confirms current model names and prices from OpenAI's docs before coding |
| B10 | 2026-11-28 | Embedding setup copied from Libra: Hugging Face Text Embeddings Inference (TEI) serving `Qwen/Qwen3-Embedding-0.6B`, vectors cut to 768 dimensions, `search_query:` and `search_document:` prefixes, called over HTTP at `/embed` | Proven in Libra's production; one model family for every vector |
| B11 | 2026-11-28 | Two embedding lanes behind the gateway: `interactive` (search queries, a profile after upload) and `bulk` (job ingestion, backfills). Bulk never delays interactive | Libra's lesson: ingestion bursts must not slow a user's search |
| B12 | 2026-11-28 | Every stored vector records its model, dimension and prompt version. Vectors from different models are never compared. A fallback provider is allowed only if it serves the same model | Libra's fallback served a different model size, which is not vector-compatible |
| B13 | 2026-11-28 | Job embeddings come from a compact text (title, summary, skills, key requirements) and are recomputed only when the content hash changes | Cheaper and searches better than a long noisy description |
| B14 | 2026-11-28 | Development uses the TEI CPU image in Docker Compose for small batches and tests; the full job index is embedded on a GPU endpoint | The dev machine has no GPU and little free memory |
| B15 | 2026-11-28 | Development shares one infrastructure stack (`elip-infra`: Postgres on 5544, TEI on 8544). Each session gets its own database and ports through `.env.session`. The API, worker and web run as local processes | Five sessions run at once on a machine with little free memory; one Postgres with many databases is cheap, five stacks are not |
| B16 | 2026-11-28 | Worker sessions run with permission mode `auto` | They must finish without a human, and `auto` still blocks risky actions, unlike bypassing all checks |
| B17 | 2026-11-28 | The test suite runs on a fake LLM and embedding provider, with no keys and no network | `make check` must be fast, free and repeatable in every session |
| B18 | 2026-11-28 | The orchestrator does not use Libra's running embedding endpoint | It is another product's production service; we copy its design, not its capacity |
| B19 | 2026-11-28 | OpenAI models: `gpt-6.2-sol` for the smart tier, `gpt-6-luna` for the fast tier, both set in config | Chosen by the Foundation session from OpenAI's docs; the orchestrator confirmed both exist on Anand's key and return valid structured output through the gateway |
| B20 | 2026-11-28 | On this machine TEI runs on CPU under a 5 GB memory cap. It is used for queries, profiles and a few hundred jobs. The full job index waits for the GPU | Uncapped it used 8 GB and exhausted the machine. Capped, the orchestrator measured 2.5 GB, 768-dimension vectors, correct ranking, about 1 s for a short text and 8 s for a 600-token text |
| B21 | 2026-11-28 | Until the prompt registry is merged, prompts are files at `backend/app/<module>/prompts/<name>.v<N>.md` | Three sessions need prompts before the registry exists; one convention lets the registry adopt them unchanged |
| B22 | 2026-11-28 | Eval targets have fixed paths: `app.jobs.enrich:enrich_posting`, `app.people.parsing:parse_resume_text`, `app.matching.judge:judge_pair` | The eval session and the three module sessions run in parallel and must agree on names in advance |
| B23 | 2026-11-28 | Google sign-in is built and tested against a mock, and switched on by config. Real Google credentials come from Anand later | No credentials exist yet and sign-in by email code is enough to proceed |
| B24 | 2026-11-28 | Spending limits for real OpenAI calls in wave 2: Jobs 15, People 3, Evals 5, Match engine 6 US dollars | Bounded cost while still proving results on real calls |
| B25 | 2026-11-28 | Where a person can work from is an implicit hard requirement. An on-site or hybrid job in a place the person cannot work from is ruled out, with the reason shown, unless the person has said they would relocate. A remote job that does not say where it hires is kept and the question goes in `to_check` | Showing a Barcelona on-site job to someone in Bengaluru is noise. The match judge already works this way (prompt `judge.v2`); the `match` golden set v1 labelled such pairs "stretch", so the two disagree until the set is revised |
| B26 | 2026-11-28 | A new step, P1-S8 Match quality, runs after integration: build `match` golden set v2 on real ingested jobs under B25, with real positive pairs, then tune retrieval and the judge until every threshold passes. The Phase 1 gate needs it | On golden set v1 the real judge scored 0 hard failures but 0.62 status accuracy, because it ruled out all 22 "stretch" pairs, and v1 has almost no positive pairs to measure |
| B27 | 2026-11-28 | Embedding prompt format follows Qwen3's own: queries are `Instruct: <task>\nQuery: <text>`, documents have no prefix. `EMBEDDING_VERSION` becomes `v2`. This replaces the `search_query:` and `search_document:` prefixes of B10 | P1-S2 measured it on the same vectors: with the old prefix a few jobs ranked high for unrelated searches; with the instruction format a search for a customer success manager returned customer success jobs. Only 327 jobs were embedded, so changing now costs nothing |
| B28 | 2026-11-28 | The real job index lives in the database `elip_real` (38,538 open jobs, 431 companies). Sessions that need real data get a copy of it | Ingesting and enriching it again would cost about 8 US dollars and an hour each time |
| B29 | 2026-11-28 | Until a GPU is available, jobs that can be done from India or remotely are embedded on CPU first | Matching then works with real vectors for an India-based person, which is what the gate flow and Anand's own test need; the rest of the index is found by full-text search meanwhile |
| B30 | 2026-11-28 | A17 replaces B10, B14, B20, B27 and B29 for the default provider: OpenAI vectors need no prefix or instruction; stored model stamp `openai/text-embedding-3-small`. A15 (GPU) is no longer needed | The Azure and AWS accounts offered could not start a GPU; OpenAI embeds the full index in minutes for about 0.13 US dollars |
| B31 | 2026-11-28 | Budget enforcement for A18: one shared spend ledger for all sessions and databases; the gateway refuses every real call once the ledger reaches 45 US dollars. The 5 dollar margin covers in-flight calls and any gap between our price table and OpenAI's bill. Spend before the ledger existed (11.55) is entered as its opening balance | Each session has its own database, so per-database `llm_calls` sums cannot see total spend. Our cost figures are computed from a price table, so the stop line sits below the real limit |
| B32 | 2026-11-28 | Remaining budget plan: P1-S7 at most 5 (was 8); P1-S8 at most 8; Phases 2 to 5 share what is left, about 20. The full job index is not re-enriched (8.34 each time) without a decision recorded here | 45 minus 11.55 spent leaves 33.45 to finish the whole product |
| B33 | 2026-11-28 | Four Phase 2 backend steps (Memory, Resume tailoring, Digest, Candidate agent) start while P1-S7 is still running. They build in their own subpackages on the fake provider and may make real OpenAI calls only after the budget guard is merged to their branch. Limits: Memory 2, Tailoring 2, Digest 1, Agent 3 US dollars | Anand asked to move faster. These parts do not touch what Integration is changing, and the fake provider keeps them inside A18 until the guard exists |
| B34 | 2026-11-28 | Replies that contain a person's data (resume parsing, memory extraction, agent turns, tailoring drafts) are never stored in the response cache | P2-S5 found that a cached resume parse outlives account deletion. The cache is for evals and job enrichment |
| B35 | 2026-11-28 | Account deletion also removes the person's now-empty file folder | The folder name is the profile id |
| B36 | 2026-11-28 | Open for Anand, needed before Phase 3: whether a hire record survives a candidate's account deletion in anonymised form for invoicing. Orchestrator's recommendation: yes | The fee is owed regardless of the candidate's later choices; today the record is deleted |
| B37 | 2026-11-28 | Each module gets `export_for_user` and `delete_for_user` in its `service.py`, and `core/account.py` calls those instead of reading other modules' tables. Done in P2-S8 | Export and deletion must not silently miss tables that later steps add |
| B38 | 2026-11-28 | `web/test-results/screenshots/` is not tracked in git. Screenshots from real runs, in their own folders, stay tracked | Every e2e run rewrites them, which caused 28 binary merge conflicts in one merge |
| B39 | 2026-11-28 | Resolves B36 under A19: a hire record survives a candidate's account deletion in anonymised form (no name, no contact details, no link to a profile), keeping only what invoicing needs: the organization, role title, dates, base salary and fee | The fee is owed regardless of what the candidate does later, and the company's books must stay consistent |
| B40 | 2026-11-29 | A separate step, P2-S10, takes the match judge to v6 with a 3 US dollar limit: iterate on a 62-case subset, one full run, and report on a 25-case hold-out it never looked at | P2-S8 left two judge gaps and correctly stopped at its run limit; a hold-out keeps the next round honest |
| B41 | 2026-11-29 | Phase 3 backend steps start beside the Phase 2 gate, at most four worker sessions at once on this laptop | The company side lives in its own subpackages; five sessions ran the CPU at 86 C with 4 GB free |
| B42 | 2026-11-29 | The dev app is stopped whenever the orchestrator runs `make e2e` on main, and restarted after | The browser tests could otherwise reuse the running servers, which use the real provider and the real database |
| B43 | 2026-11-29 | A company never reads the candidate-facing judge text. Each shortlist entry gets its own explanation, written for the company from the company's view of the person plus a coded list of "shareable wants" (kind of work, work mode, seniority aim, location openness, industry interest). Salary floors, dealbreakers, blocked employers, reasons for leaving and the person's own words are never inputs. The P3-S2 guard stays as a second check | P3-S2 found the judge naming private salary floors in 4 of its cases; stripping text after the fact is fragile and removed a whole appeal line in one case |
