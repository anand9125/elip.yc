#!/usr/bin/env bash
# Started by Playwright (web/playwright.config.ts): the API and the worker on
# the e2e database, with the fake LLM and embedding providers and their
# product-shaped replies (app/core/fake_replies.py). The database is
# `<DB_NAME>_e2e`, created, migrated and seeded with the fixtures here, so the
# e2e never touches the real job index.
set -euo pipefail
cd "$(dirname "$0")/../backend"
port=$1
log=$2
# Refuse anything but an e2e database: this script migrates and seeds, and
# DB_NAME falls back to .env.session (the real-index copy) when unset.
case "${DB_NAME:-}" in
  *_e2e) ;;
  *) echo "e2e-backend.sh: refusing to run on DB_NAME='${DB_NAME:-}' (must end in _e2e)" >&2; exit 64 ;;
esac
export LLM_PROVIDER=fake EMBEDDING_PROVIDER=fake FAKE_REPLIES=true
# The helpers read sign-in codes from the API log: never depend on the mail catcher.
export EMAIL_PROVIDER=console
uv run python -m app.core.db_admin migrate >/dev/null
uv run python -m scripts.seed >/dev/null
uv run python -m app.core.worker >"${log%.log}.worker.log" 2>&1 &
worker=$!
trap 'kill $worker 2>/dev/null || true' EXIT INT TERM
uv run uvicorn app.main:app --host 127.0.0.1 --port "$port" >"$log" 2>&1
