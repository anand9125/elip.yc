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
| A5 | Rest of the stack | FastAPI, Postgres 16 + pgvector, SQLAlchemy + Alembic, Postgres-backed queue, Next.js + TypeScript + Tailwind + shadcn/ui, Docker Compose | PROPOSED |
| A6 | First market | India plus remote jobs; country is a field everywhere | PROPOSED |
| A7 | LLM and embedding provider | OpenAI for both. The gateway keeps the provider and models as config values | DECIDED (Anand, 2026-11-28) |
| A8 | Product name | Codename `elip-yc` in code; public name is one config value, chosen before Phase 5 | PROPOSED |
| A9 | The `matchwise` folder | It is a 257-line start on the jobs index from earlier today (Greenhouse, Lever and Ashby ingestion). Proposal: the Jobs step ports its useful parts; the folder itself is left untouched | PROPOSED |
| A10 | Code hosting | Local git now; a private GitHub repo with CI once Anand names the account | PROPOSED |
| A11 | Production hosting | Decided at the start of Phase 4. Everything runs in Docker from day one, so the choice stays open | PROPOSED |
| A12 | How sessions are launched | The orchestrator starts each worker as its own Claude Code session in a named tmux window, in its own git worktree, pointed at its brief. Anand can attach to any of them | PROPOSED |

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
| B9 | 2026-11-28 | Embeddings use OpenAI `text-embedding-3-small` (1536 dimensions). We embed jobs, profiles and search queries. A job is embedded from a compact text (title, summary, skills, key requirements), not its full description, and only when its content hash changes | Jobs are the bulk of the volume; a compact text is cheaper and searches better than a long noisy description. The worker session confirms current model names and prices from OpenAI's docs before coding |
