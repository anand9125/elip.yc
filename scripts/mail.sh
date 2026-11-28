#!/usr/bin/env bash
# `make mail`: print the local mail inbox URL and open it in a browser.
set -euo pipefail
url="http://localhost:${MAIL_WEB_PORT:-8025}"
if curl -fsS -m 2 "$url/api/v1/info" >/dev/null 2>&1; then
  echo "Mail inbox: $url"
else
  echo "Mail inbox: $url (not running: start it with 'make infra')"
  exit 1
fi
if [ -z "${NO_OPEN:-}" ]; then
  if command -v xdg-open >/dev/null 2>&1; then xdg-open "$url" >/dev/null 2>&1 || true
  elif command -v open >/dev/null 2>&1; then open "$url" || true
  fi
fi
