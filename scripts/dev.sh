#!/usr/bin/env bash
# `make dev`: the API, the queue worker and the web app together, in one
# terminal, with prefixed output. Ctrl-C stops all three. Without the worker,
# resume parsing and match runs (queue tasks) would wait forever.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/dev-env.sh

pids=()
stop() {
  trap - INT TERM EXIT
  for pid in "${pids[@]}"; do kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true; done
  wait 2>/dev/null || true
}
trap stop INT TERM EXIT

run() { # name, then the command; each runs in its own process group
  local name=$1; shift
  setsid bash -c "$* 2>&1 | sed -u 's/^/[$name] /'" &
  pids+=($!)
}

(cd web && pnpm install --frozen-lockfile >/dev/null)
mail="http://localhost:${MAIL_WEB_PORT:-8025}"
if curl -fsS -m 2 "$mail/api/v1/info" >/dev/null 2>&1; then mail_state="$mail"
else mail_state="$mail (not running: 'make infra'; emails go to the log)"; fi
echo "api http://localhost:$API_PORT  web http://localhost:$WEB_PORT  database $DB_NAME"
echo "mail inbox $mail_state"
echo "scheduled jobs: make jobs   demo world: make demo   setup check: make doctor"
run api    "cd backend && exec uv run uvicorn app.main:app --host 0.0.0.0 --port $API_PORT --reload"
run worker "cd backend && exec uv run python -m app.core.worker"
run web    "cd web && exec pnpm dev --port $WEB_PORT"
wait -n
