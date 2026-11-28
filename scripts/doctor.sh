#!/usr/bin/env bash
# `make doctor`: is this machine ready to run the app? Plain-word answers.
set -uo pipefail
cd "$(dirname "$0")/.."
source scripts/dev-env.sh
echo "Checking the local setup (database $DB_NAME, api $API_PORT, web $WEB_PORT)"
for tool in uv pnpm; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "  FAIL  $tool is not installed. Install it, then run 'make install'."
    [ "$tool" = uv ] && exit 1
  fi
done
cd backend && exec uv run python -m scripts.doctor
