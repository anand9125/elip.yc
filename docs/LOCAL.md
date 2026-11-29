# Running it locally

Everything runs on your machine: Postgres and a mail inbox in Docker, the API,
the worker and the web app as local processes. Nothing here needs a real email
provider or a server.

## First run

You need Docker, `uv`, `pnpm` (Node 22+) and `make`. Then:

```sh
cp .env.example .env  # settings; put your OPENAI_API_KEY in it, or see below
make install          # backend and web dependencies
make infra            # Postgres (port 5544) and the mail inbox (8025, SMTP 1025)
make db               # create this session's database and migrate it
make demo             # a ready-to-test world (see below); no paid calls
make dev              # API, worker and web app together; Ctrl-C stops all three
```

No OpenAI key? Set `LLM_PROVIDER=fake` and `EMBEDDING_PROVIDER=fake` in `.env`:
everything works and costs nothing, with canned model replies.

If your shell exports a `DOCKER_HOST` that nobody answers on, the make
targets notice, ignore it and use the Docker that is running (`make doctor`
warns about it). Plain `docker` commands in that shell still fail until you
`unset DOCKER_HOST`.

`make dev` prints where everything is:

```
api http://localhost:8100  web http://localhost:3100  database elip_dev
mail inbox http://localhost:8025
```

The ports and the database name come from `.env.session` (or the defaults
8100, 3100 and `elip_dev`). `make doctor` checks all of this and says in plain
words what is missing.

**Keep the demo world in a database of its own** when your database also holds
real data (a copy of the index): the matching engine treats demo jobs like
any other. For example:

```sh
DB_NAME=elip_demo make db demo
DB_NAME=elip_demo make dev
```

## Signing in

1. Open the web app and go to **Sign in**.
2. Enter an email (any demo email from the table below, or your own).
3. Open the mail inbox: `make mail` prints the URL and opens it.
4. The newest message is the code; it also has a button back to the sign-in
   page. Type the code in.

The first sign-in with a new email creates a candidate account.

## Reading email

In development every email the app sends (sign-in codes, the morning digest,
introduction emails) goes to the local mail catcher, Mailpit. Its inbox at
<http://localhost:8025> shows each message as HTML, as text and as raw source,
and every link in it is clickable.

- The sender is chosen in `backend/app/core/email.py`. When `EMAIL_PROVIDER`
  is not set and `APP_ENV=development`, it sends over SMTP to
  `localhost:1025`. When the catcher is not running, each email is written to
  the API or worker log instead (look for `email (console)`), so nothing is
  lost. Start the catcher with `make infra`; no restart is needed.
- `EMAIL_PROVIDER=console` always writes to the log; `EMAIL_PROVIDER=smtp`
  uses the `SMTP_*` settings. Tests always use the console sender.
- The inbox keeps the last 2,000 messages, in memory. Restarting the
  container (`make infra-down`, `make infra`) empties it.
- Every email shares one layout (`backend/app/core/email_layout.py`): plain,
  dark-mode aware, with a text version, and the product name from config.

## The demo world

`make demo` builds the same world every time (it removes the previous demo
world first, so running it twice changes nothing), and prints this table.
Every demo account uses the `@demo.example.com` domain.

| Sign in as | What is there |
| --- | --- |
| `admin@demo.example.com` | Admin: the pending company to approve, the hires and invoices |
| `nw.owner@demo.example.com` | Owner of Northwind Labs (approved): three open roles with shortlists and explanations, one paused role, one draft, two hires (one paid, one inside its refund window) |
| `nw.member@demo.example.com` | Member of Northwind Labs: shortlists, introductions, a hosted application |
| `bb.owner@demo.example.com` | Owner of Bluebird Health, waiting for approval |
| `asha@demo.example.com` | Candidate: matches kept and set aside, rules, a chat, a digest, a tailored resume in each state, an introduction request |
| `ben@demo.example.com` | Candidate who applied to the hosted Product Designer role |
| `chloe@demo.example.com` | Candidate who declined an introduction |
| `dev@demo.example.com` | Candidate who accepted an introduction and was hired (paid) |
| `elena@demo.example.com` | Candidate who accepted and was hired (refund window still open) |
| `farid@demo.example.com` | Candidate whose introduction request expired |

The world is written straight to the tables from prepared data
(`backend/scripts/demo/world.json`): matches, explanations and chat messages
are prepared text, not model output. Nothing is queued, so the worker does not
pick anything up either.

`make demo-reset` removes the demo world and nothing else: the demo users and
everything they own, the two demo organizations and everything under them, the
demo companies and their jobs, and audit rows about them. The invoice counter
is not touched (demo invoices are numbered from 9901).

## Scheduled jobs

The worker started by `make dev` also runs the scheduled jobs:

```
$ make jobs
job                      cron (UTC)     next run (UTC)     state what
companies.intro_expiry   */15 * * * *   2026-11-29 10:15   on    Expire introduction requests past their date
delivery.digest_tick     */15 * * * *   -                  OFF   Queue the morning digests that are due
jobs.refresh             0 */6 * * *    -                  OFF   Refresh every job board (...can cost money)
```

- The digest tick is **off in development**: each due digest runs a paid
  match search for that person, so `make dev` with a real key spends nothing
  until you click something. Turn it on with `DIGEST_TICK_ENABLED=true` in
  `.env`. Send one person's digest by hand with
  `cd backend && uv run python -m app.delivery.digest run <email>` (add
  `--no-matching` to reuse today's matches, which costs nothing), or run the
  tick once for everyone due with `make job id=delivery.digest_tick`. The
  digests it queues are done by the running worker, and the emails land in
  the inbox.
- `jobs.refresh` is **off in development**: it fetches every board and enriches
  changed jobs with the model, which costs money. Turn it on with
  `JOBS_REFRESH_ENABLED=true` in `.env`, or run it once with
  `make job id=jobs.refresh force=1`.

## What costs money

Only real OpenAI calls. They happen when `LLM_PROVIDER=openai` and a key is
set, and something calls the model: resume parsing, the chat, matching (the
judge), tailoring, company explanations, role intake, job enrichment, and the
OpenAI embeddings (`EMBEDDING_PROVIDER=openai`).

- To spend nothing, set `LLM_PROVIDER=fake` and `EMBEDDING_PROVIDER=fake`.
- Every real call is checked against the shared ledger: the gateway refuses
  calls once the total reaches the guard (`LLM_HARD_BUDGET_USD`, 45 dollars).
  `make budget` shows the spend; `make doctor` shows what is left.
- `make demo`, `make demo-reset`, `make jobs`, `make doctor` and `make mail`
  never call a model.

## Resetting

| To reset | Run |
| --- | --- |
| The demo world only | `make demo-reset` (or `make demo` to rebuild it) |
| The mail inbox | delete messages in the inbox, or restart: `make infra-down && make infra` |
| A database's schema | `make db` migrates it to the latest version |
| Everything in Docker (all databases!) | `make infra-down`, then `docker volume rm elip-infra_pgdata` |

## When something is wrong

Run `make doctor`. It checks Docker, the database, the migrations, the OpenAI
key, the ports, the mail inbox and the budget, and prints what to do:

```
  ok    docker      Docker is up; running: mailpit, postgres.
  FAIL  database    Postgres does not answer on localhost:5544. Start it with `make infra`.
```
