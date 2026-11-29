# Deployment

Production runs on one Azure VM, shared with another app (careerai), and is deployed from
`main` by GitHub Actions.

| | |
|---|---|
| VM | `careerai-vm`, resource group `careerai`, region `uaenorth`, arm64, Ubuntu 24.04, IP `20.74.247.210` |
| App directory | `/opt/kith` on the VM |
| Stack | `docker-compose.prod.yml`: `postgres` (pgvector), `api`, `worker`, `web` |
| TLS and ports | The VM's edge Caddy, run by the careerai stack in `/opt/careerai`. This stack publishes no ports |

```
 browser ── 443 ── edge Caddy (careerai stack) ── network "edge" ── web :3100 ── /api ── api :8100
                                                                                         │
                                                             worker (queue, schedules) ──┴── postgres
```

- The `api` container migrates the database, then serves. The `worker` starts once the API
  is healthy. The six-hourly job refresh is **off** unless `JOBS_REFRESH_ENABLED=true` is in `.env`
  (it pays for a model call per new or changed posting). In production the worker runs the digest tick,
  which makes paid model calls (a match search per due digest), up to `LLM_HARD_BUDGET_USD`.
- Uploaded files are in the `kith_files` volume, the database in `kith_pgdata`.
- `web` has a fixed address (`172.31.0.10`) and Caddy has one on the `edge` network
  (`172.30.0.2`). Both are listed in `TRUSTED_PROXIES`, so sign-in limits see the visitor's
  real address.

## Pipeline

`.github/workflows/ci.yml` runs on every push to `main` and every pull request:

| Job | Runs |
|---|---|
| `backend` | ruff (lint and format), mypy, pytest against Postgres with pgvector, on the fake providers |
| `web` | eslint, `tsc`, vitest, `next build` |
| `e2e` | Checks the production stack files, then the Playwright suite on the fake providers |

`.github/workflows/deploy.yml` starts when CI succeeds on a push to `main`:

1. **Build.** The API and web images are built on an arm64 runner and pushed to GHCR as
   `ghcr.io/anand9125/elip-yc-api` and `elip-yc-web`, tagged with the commit SHA and `latest`.
   The site's public address (`APP_DOMAIN`) is fixed into the web image here.
2. **Roll out.** The job copies the stack files to `/opt/kith` and runs `deploy.sh <sha>` over
   SSH. The script pulls the images, runs `docker compose up -d --wait`, writes this site's
   block to `/opt/caddy-sites/kith.caddy` and reloads the edge Caddy when the block changed.
3. **Smoke test.** The job requests `/`, `/sign-in` and `/api/me` over HTTPS.

If the new containers do not become healthy, `deploy.sh` puts the previous tag back and the job
fails. Migrations are not reverted, so keep them compatible with the previous release.

**Repository settings the workflow reads** (Settings → Secrets and variables → Actions):

| Name | Kind | Value |
|---|---|---|
| `DEPLOY_SSH_KEY` | secret | Private key of the deploy key authorised for `azureuser` on the VM |
| `DEPLOY_HOST` | variable | VM public IP |
| `DEPLOY_USER` | variable | `azureuser` |
| `DEPLOY_KNOWN_HOSTS` | variable | The VM's SSH host key line |
| `APP_DOMAIN` | variable | The public hostname, without `https://` |

The images are private. They are pulled with the job's own short-lived `GITHUB_TOKEN`; no
registry password is stored on the VM.

## Manual deploy and rollback

Actions → **Deploy** → **Run workflow**. Leave `image_tag` empty to build and deploy the
selected branch, or set it to an earlier commit SHA to put that release back without rebuilding.

## Settings and secrets

Everything is in `/opt/kith/.env` on the VM (mode `600`), not in the repository or in GitHub.
After editing it, apply with:

```sh
cd /opt/kith && IMAGE_TAG=$(cat .release) docker compose -f docker-compose.prod.yml up -d
```

| Setting | Notes |
|---|---|
| `APP_DOMAIN` | The public hostname. `deploy.sh` writes the Caddy site block from it |
| `APP_ENV=production`, `DEV_AUTH_ENABLED=false` | Secure cookies, HSTS, no development sign-in |
| `DB_USER`, `DB_PASSWORD`, `DB_NAME` | Used by both Postgres and the app |
| `AUTH_SECRET` | Generated on the VM. Rotating it ends every signed link |
| `TRUSTED_PROXIES` | `["172.31.0.10","172.30.0.2"]` |
| `CORS_ORIGINS`, `WEB_URL` | `["https://<APP_DOMAIN>"]` and `https://<APP_DOMAIN>` |
| `OPENAI_API_KEY`, `LLM_HARD_BUDGET_USD` | The gateway refuses real calls once the ledger reaches the budget |
| `EMAIL_PROVIDER`, `EMAIL_FROM`, `SMTP_*` | Sign-in codes are emailed, so nobody can sign in until `EMAIL_PROVIDER=smtp` works |

## Operations

```sh
ssh azureuser@20.74.247.210
cd /opt/kith && export IMAGE_TAG=$(cat .release)
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs -f api worker
docker compose -f docker-compose.prod.yml exec api python -c "import urllib.request;print(urllib.request.urlopen('http://localhost:8100/health').read().decode())"
```

- **Backups.** Cron runs `backup.sh` daily at 21:45 UTC: `pg_dumpall` of the app database and
  the spend ledger, compressed, in `/opt/kith/backups`, kept for 7 days. They are on the VM's
  own disk and do not include uploaded files. A deleted account must not come back from a
  restore (see `docs/SECURITY.md`).
- **Demo world.** The image has no `scripts/` or fixtures, so `make demo` does not run on the
  server.

## Setting up on a new VM

1. The VM needs Docker with the Compose plugin and the edge Caddy from the careerai stack (it
   creates the `edge` network and reads `/opt/caddy-sites/*.caddy`).
2. Create `/opt/kith` owned by the deploy user and write `.env` there (table above).
3. Add the deploy public key to the user's `authorized_keys`, set the repository variables,
   point the DNS record at the VM and run the **Deploy** workflow.
